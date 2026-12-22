// SPDX-License-Identifier: Apache-2.0
// Validates renovate.json using the pinned Renovate implementation, preset files
// checked out from the exact tag in renovate.json, and real repository files.
import assert from 'node:assert/strict';
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import { describe, test } from 'node:test';
import { getConfig } from '/usr/local/renovate/dist/config/defaults.js';
import { GlobalConfig } from '/usr/local/renovate/dist/config/global.js';
import { resolveConfigPresets } from '/usr/local/renovate/dist/config/presets/index.js';
import { mergeChildConfig } from '/usr/local/renovate/dist/config/utils.js';
import { validateConfig } from '/usr/local/renovate/dist/config/validation.js';
import { init } from '/usr/local/renovate/dist/logger/index.js';
import { extractPackageFile as regexExtract } from '/usr/local/renovate/dist/modules/manager/custom/regex/index.js';
import { extractPackageFile as actionsExtract } from '/usr/local/renovate/dist/modules/manager/github-actions/extract.js';
import { extractPackageFile as configExtract } from '/usr/local/renovate/dist/modules/manager/renovate-config/extract.js';
import { GithubHttp } from '/usr/local/renovate/dist/util/http/github.js';
import { applyPackageRules } from '/usr/local/renovate/dist/util/package-rules/index.js';
import { doAutoReplace } from '/usr/local/renovate/dist/workers/repository/update/branch/auto-replace.js';
import { branchifyUpgrades } from '/usr/local/renovate/dist/workers/repository/updates/branchify.js';

await init();

const work = mkdtempSync(join(tmpdir(), 'rq-renovate-'));
GlobalConfig.set({ localDir: work, cacheDir: join(work, 'cache') });
process.on('exit', () => rmSync(work, { recursive: true, force: true }));

const presetDir = process.env.PRESET_DIR ?? '.renovate-preset';
const publisher = 'Living-Proof-Labs/collaboration-guidelines';
const localConfig = JSON.parse(readFileSync('renovate.json', 'utf8'));
const presetRefMatch = localConfig.extends[0].match(
  /^github>Living-Proof-Labs\/collaboration-guidelines:renovate-batching\/consumers#(v[0-9]+\.[0-9]+\.[0-9]+)$/,
);
assert.ok(presetRefMatch, `Unexpected extends entry: ${localConfig.extends[0]}`);
const presetTag = presetRefMatch[1];
const presetFiles = ['renovate-preset.json', 'renovate-batching.json', 'renovate-internal-batch.json'];

function mockPresetReads(t) {
  t.mock.method(GithubHttp.prototype, 'getJsonUnchecked', async (path, { baseUrl }) => {
    const file = presetFiles.find((name) => path === `repos/${publisher}/contents/${name}?ref=${presetTag}`);
    assert.equal(baseUrl, 'https://api.github.com/');
    assert.ok(file, `unexpected preset read: ${path}`);
    return { body: { content: readFileSync(join(presetDir, file)).toString('base64') } };
  });
}

async function loadEffectiveConfig() {
  const { config, visitedPresets } = await resolveConfigPresets(localConfig);
  assert.ok(visitedPresets.merged.includes(`github>${publisher}//renovate-preset#${presetTag}`));
  assert.ok(
    visitedPresets.merged.some((value) =>
      value.startsWith(`github>${publisher}//renovate-internal-batch#${presetTag}(`),
    ),
  );
  const { errors, warnings } = await validateConfig('repo', config, true);
  assert.deepEqual([...errors, ...warnings], []);
  return mergeChildConfig(getConfig(), config);
}

function walkFiles(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      out.push(...walkFiles(full));
    } else {
      out.push(relative('.', full).replaceAll('\\', '/'));
    }
  }
  return out;
}

function matchesPatternList(file, patterns) {
  return patterns.some((pattern) => {
    assert.ok(pattern.startsWith('/') && pattern.endsWith('/'), `expected regex pattern: ${pattern}`);
    return new RegExp(pattern.slice(1, -1)).test(file);
  });
}

describe('release-qualification Renovate configuration', () => {
  test('resolves preset cleanly and disables automerge for all update types and groups', async (t) => {
    mockPresetReads(t);
    const config = await loadEffectiveConfig();

    assert.equal(config.automerge, false);
    assert.equal(config.platformAutomerge, false);
    assert.ok(config.enabledManagers.includes('devcontainer'));
    assert.ok(config.enabledManagers.includes('custom.regex'));
    assert.ok(config.enabledManagers.includes('github-actions'));
    assert.ok(config.enabledManagers.includes('pip-compile'));
    assert.ok(config.enabledManagers.includes('renovate-config'));

    const cases = [
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.github/workflows/qualify.yml' },
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof-gazebo', packageFile: '.github/workflows/qualify.yml' },
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.github/workflows/verify.yml' },
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.github/workflows/verify-and-report.yml' },
      { manager: 'devcontainer', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.devcontainer/devcontainer.json' },
      { manager: 'github-actions', datasource: 'github-tags', packageName: 'Living-Proof-Labs/verify-action', packageFile: '.github/workflows/verify.yml' },
      { manager: 'github-actions', datasource: 'github-tags', packageName: 'actions/checkout', packageFile: '.github/workflows/verify.yml' },
      { manager: 'renovate-config', datasource: 'github-tags', packageName: publisher, packageFile: 'renovate.json' },
      { manager: 'pip-compile', datasource: 'pypi', packageName: 'livingproof-reporter', packageFile: 'tools/manual/requirements.in' },
      { manager: 'pip-compile', datasource: 'pypi', packageName: 'zensical', packageFile: 'tools/manual/requirements.in' },
    ];

    for (const dep of cases) {
      for (const updateType of ['major', 'minor', 'patch', 'digest', 'pin', 'pinDigest']) {
        const applied = await applyPackageRules(
          { ...config, ...dep, depName: dep.packageName, updateType },
          'proposal-only check',
        );
        assert.equal(applied.automerge, false, `${dep.packageName} (${dep.manager}, ${updateType}) automerge`);
        assert.equal(
          applied.platformAutomerge,
          false,
          `${dep.packageName} (${dep.manager}, ${updateType}) platformAutomerge`,
        );
      }
      const alertRule = await applyPackageRules(
        { ...config, ...dep, depName: dep.packageName, updateType: 'patch', isVulnerabilityAlert: true },
        'proposal-only alert check',
      );
      assert.equal(alertRule.automerge, false, `${dep.packageName} vulnerability alert automerge`);
      assert.equal(alertRule.platformAutomerge, false, `${dep.packageName} vulnerability alert platformAutomerge`);
    }

    // Grouped internal updates (including majors) keep both merge switches off.
    const internalDeps = [
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', depName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.github/workflows/qualify.yml', currentValue: '17.8.17', currentDigest: 'sha256:' + '0'.repeat(64), updateType: 'major' },
      { manager: 'custom.regex', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof-gazebo', depName: 'ghcr.io/living-proof-labs/livingproof-gazebo', packageFile: '.github/workflows/qualify.yml', currentValue: '17.8.17', currentDigest: 'sha256:' + '1'.repeat(64), updateType: 'major' },
      { manager: 'github-actions', datasource: 'github-tags', packageName: 'Living-Proof-Labs/verify-action', depName: 'Living-Proof-Labs/verify-action', packageFile: '.github/workflows/verify.yml', currentValue: 'v1.7.1', updateType: 'major' },
    ];
    const updates = Object.fromEntries(
      ['custom.regex', 'github-actions'].map((mgr) => [
        mgr,
        internalDeps
          .filter((d) => d.manager === mgr)
          .map((d) => ({
            packageFile: d.packageFile,
            deps: [{ ...d, updates: [{ updateType: d.updateType, newValue: '99.0.0', newVersion: '99.0.0' }] }],
          })),
      ]),
    );
    const { branches } = await branchifyUpgrades({ ...config, semanticCommits: 'enabled', errors: [], warnings: [] }, updates);
    assert.equal(branches.length, 1);
    assert.equal(branches[0].branchName, 'renovate/living-proof-labs-internal');
    assert.equal(branches[0].automerge, false);
    assert.equal(branches[0].platformAutomerge, false);

    // Ungrouped external major updates and vulnerability alerts also keep both merge switches off.
    const extraBranches = await branchifyUpgrades(
      { ...config, semanticCommits: 'enabled', errors: [], warnings: [] },
      {
        'github-actions': [
          {
            packageFile: '.github/workflows/verify.yml',
            deps: [
              {
                manager: 'github-actions',
                datasource: 'github-tags',
                packageName: 'actions/checkout',
                depName: 'actions/checkout',
                currentValue: 'v7.0.1',
                updates: [{ updateType: 'major', newValue: 'v8.0.0', newVersion: '8.0.0' }],
              },
            ],
          },
        ],
        'pip-compile': [
          {
            packageFile: 'tools/manual/requirements.in',
            deps: [
              {
                manager: 'pip-compile',
                datasource: 'pypi',
                packageName: 'zensical',
                depName: 'zensical',
                currentValue: '0.0.1',
                updates: [
                  {
                    updateType: 'patch',
                    newValue: '0.0.2',
                    newVersion: '0.0.2',
                    isVulnerabilityAlert: true,
                    force: config.vulnerabilityAlerts,
                  },
                ],
              },
            ],
          },
        ],
      },
    );
    const extraNames = extraBranches.branches.map((b) => b.branchName);
    console.log('extraBranches:', extraNames);
    assert.ok(extraNames.some((n) => n.includes('checkout')), `expected checkout branch in ${JSON.stringify(extraNames)}`);
    assert.ok(extraNames.some((n) => n.endsWith('-vulnerability')), `expected vulnerability branch in ${JSON.stringify(extraNames)}`);
    for (const branch of extraBranches.branches) {
      assert.equal(branch.automerge, false, `${branch.branchName} automerge`);
      assert.equal(branch.platformAutomerge, false, `${branch.branchName} platformAutomerge`);
    }
  });

  test('extracts exactly the four digest-pinned runtime declarations and skips history/docs', async (t) => {
    mockPresetReads(t);
    const config = await loadEffectiveConfig();
    const imageManagers = config.customManagers.filter((m) => m.datasourceTemplate === 'docker');
    assert.equal(imageManagers.length, 2);

    const files = [...walkFiles('.github'), ...walkFiles('qualification'), ...walkFiles('docs')];
    const found = [];
    for (const file of files) {
      for (const manager of imageManagers) {
        if (!matchesPatternList(file, manager.managerFilePatterns)) {
          continue;
        }
        const content = readFileSync(file, 'utf8');
        const extracted = regexExtract(content, file, manager);
        if (!extracted) {
          continue;
        }
        for (const dep of extracted.deps) {
          found.push({
            file,
            depName: dep.depName,
            currentValue: dep.currentValue,
            currentDigest: dep.currentDigest,
            datasource: dep.datasource,
            manager,
            dep,
          });
        }
      }
    }

    assert.equal(found.length, 4, `expected 4 runtime image declarations, got ${JSON.stringify(found.map((f) => [f.file, f.depName]))}`);
    const summary = found.map((f) => `${f.file}:${f.depName}`).sort();
    assert.deepEqual(summary, [
      '.github/workflows/qualify.yml:ghcr.io/living-proof-labs/livingproof',
      '.github/workflows/qualify.yml:ghcr.io/living-proof-labs/livingproof-gazebo',
      '.github/workflows/verify-and-report.yml:ghcr.io/living-proof-labs/livingproof',
      '.github/workflows/verify.yml:ghcr.io/living-proof-labs/livingproof',
    ]);
    for (const item of found) {
      assert.equal(item.datasource, 'docker');
      assert.match(item.currentValue, /^[0-9]+\.[0-9]+\.[0-9]+$/);
      assert.match(item.currentDigest, /^sha256:[0-9a-f]{64}$/);
      const applied = await applyPackageRules(
        { ...config, manager: 'custom.regex', datasource: 'docker', packageName: item.depName, depName: item.depName, packageFile: item.file, updateType: 'minor' },
        'allowedVersions check',
      );
      const allowed = new RegExp(applied.allowedVersions.slice(1, -1));
      assert.equal(allowed.test('18.0.0'), true);
      assert.equal(allowed.test('18.0.0-development'), false);
      assert.equal(allowed.test('18.0.0-rc.1'), false);
    }

    // devcontainer keeps its -development tag policy unobstructed.
    const devcontainerRule = await applyPackageRules(
      { ...config, manager: 'devcontainer', datasource: 'docker', packageName: 'ghcr.io/living-proof-labs/livingproof', depName: 'ghcr.io/living-proof-labs/livingproof', packageFile: '.devcontainer/devcontainer.json', updateType: 'minor' },
      'devcontainer allowedVersions check',
    );
    assert.equal(devcontainerRule.allowedVersions, undefined);

    // Explicitly verify qualification/last-passing.json and docs do not match.
    for (const excluded of ['qualification/last-passing.json', 'docs/qualification-matrix.md', 'docs/draft-1-qualification.md']) {
      for (const manager of imageManagers) {
        assert.equal(matchesPatternList(excluded, manager.managerFilePatterns), false, `${excluded} should not match`);
      }
    }

    // Verify paired tag + digest replacement matches exact single-pin replacement.
    for (const item of found) {
      const original = readFileSync(item.file, 'utf8');
      const newValue = '99.1.2';
      const newDigest = `sha256:${'a'.repeat(64)}`;
      const updated = await doAutoReplace(
        {
          ...item.manager,
          ...item.dep,
          manager: 'regex',
          packageFile: item.file,
          depIndex: 0,
          newValue,
          newDigest,
          autoReplaceGlobalMatch: true,
        },
        original,
        false,
      );
      assert.equal(
        updated,
        original.replace(
          `${item.depName}:${item.currentValue}@${item.currentDigest}`,
          `${item.depName}:${newValue}@${newDigest}`,
        ),
        `unexpected surrounding diff in ${item.file}`,
      );
    }

    // Smoke-check native managers inherited alongside custom.regex.
    const cfgExtracted = configExtract(readFileSync('renovate.json', 'utf8'), 'renovate.json');
    assert.equal(cfgExtracted.deps[0].depName, publisher);
    assert.equal(cfgExtracted.deps[0].currentValue, presetTag);
    const verifyExtracted = await actionsExtract(readFileSync('.github/workflows/verify.yml', 'utf8'), '.github/workflows/verify.yml', {});
    assert.ok(verifyExtracted.deps.length > 0);
  });
});
