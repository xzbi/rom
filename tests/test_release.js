const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {createHash} = require('node:crypto');
const publish = require('../scripts/release.js');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rom-release-'));
  const saved = {...process.env};
  t.after(() => {
    for (const key of ['AOSP_DIR', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT']) {
      if (saved[key] === undefined) delete process.env[key];
      else process.env[key] = saved[key];
    }
    fs.rmSync(root, {recursive: true, force: true});
  });
  Object.assign(process.env, {AOSP_DIR: root, GITHUB_RUN_ID: '123', GITHUB_RUN_ATTEMPT: '2'});
  const directory = path.join(root, 'out/target/product/RMX2185');
  fs.mkdirSync(directory, {recursive: true});
  const name = 'lineage-18.1-test-RMX2185-signed.zip';
  const file = path.join(directory, name);
  // Release tests exercise transport/checksum only; ZIP validation belongs to signing.
  fs.writeFileSync(file, 'fixture OTA bytes');
  const hash = createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  fs.writeFileSync(`${file}.sha256`, `${hash}  ${name}\n`);
  const calls = [];
  const uploaded = [];
  const context = {repo: {owner: 'test', repo: 'rom'}, sha: 'abc123'};
  const repos = {
    async createRelease(args) {
      calls.push(['create', args]);
      return {data: {id: 42}};
    },
    async uploadReleaseAsset(args) {
      const chunks = [];
      for await (const chunk of args.data) chunks.push(chunk);
      const data = Buffer.concat(chunks);
      assert.deepEqual(data, fs.readFileSync(path.join(directory, args.name)));
      assert.equal(args.headers['content-length'], data.length);
      assert.equal(args.release_id, 42);
      uploaded.push({name: args.name, size: data.length, state: 'uploaded'});
      calls.push(['upload', args.name]);
    },
    listReleaseAssets() {},
    async updateRelease(args) { calls.push(['publish', args]); },
    async getRelease() {
      calls.push(['verify']);
      return {data: {draft: false, html_url: 'https://example.invalid/release'}};
    },
  };
  const github = {
    rest: {repos},
    async paginate(method, args) {
      assert.equal(method, repos.listReleaseAssets);
      assert.equal(args.release_id, 42);
      return uploaded;
    },
  };
  return {directory, file, calls, repos, uploaded,
    run: () => publish({github, context, core: {info() {}}})};
}

test('streams OTA and checksum, verifies assets, then publishes the pinned commit', async t => {
  const f = fixture(t);
  await f.run();
  assert.deepEqual(f.calls.map(call => call[0]), ['create', 'upload', 'upload', 'publish', 'verify']);
  const args = f.calls[0][1];
  assert.equal(args.tag_name, 'lineage-18.1-RMX2185-123-2');
  assert.equal(args.target_commitish, 'abc123');
  assert.equal(args.draft, true);
  assert.equal(args.prerelease, false);
  assert.equal(f.calls[3][1].draft, false);
});

for (const scenario of ['missing OTA', 'multiple OTAs', 'missing checksum', 'corrupt OTA', 'empty OTA']) {
  test(`${scenario} fails before creating a release`, async t => {
    const f = fixture(t);
    if (scenario === 'missing OTA') fs.unlinkSync(f.file);
    if (scenario === 'multiple OTAs') fs.copyFileSync(f.file, path.join(f.directory, 'lineage-other-RMX2185-signed.zip'));
    if (scenario === 'missing checksum') fs.unlinkSync(`${f.file}.sha256`);
    if (scenario === 'corrupt OTA') fs.appendFileSync(f.file, 'changed');
    if (scenario === 'empty OTA') {
      fs.writeFileSync(f.file, '');
      const hash = createHash('sha256').digest('hex');
      fs.writeFileSync(`${f.file}.sha256`, `${hash}  ${path.basename(f.file)}\n`);
    }
    await assert.rejects(f.run());
    assert.deepEqual(f.calls, []);
  });
}

test('upload failure leaves a draft, never publishes', async t => {
  const f = fixture(t);
  f.repos.uploadReleaseAsset = async () => { throw new Error('upload failed'); };
  await assert.rejects(f.run(), /upload failed/);
  assert.deepEqual(f.calls.map(call => call[0]), ['create']);
});

test('incomplete asset readback prevents publication', async t => {
  const f = fixture(t);
  const upload = f.repos.uploadReleaseAsset;
  f.repos.uploadReleaseAsset = async args => {
    await upload(args);
    f.uploaded[0].size = 0;
  };
  await assert.rejects(f.run(), /assets incomplete/);
  assert.equal(f.calls.some(call => call[0] === 'publish'), false);
});

test('publication failure is not reported as success', async t => {
  const f = fixture(t);
  f.repos.updateRelease = async () => { throw new Error('publish failed'); };
  await assert.rejects(f.run(), /publish failed/);
});

test('a release still marked draft fails final readback', async t => {
  const f = fixture(t);
  f.repos.getRelease = async () => ({data: {draft: true}});
  await assert.rejects(f.run(), /not published/);
});
