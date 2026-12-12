const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {finished} = require('node:stream/promises');

module.exports = async ({github, context, core}) => {
  const directory = path.join(process.env.AOSP_DIR, 'out/target/product/RMX2185');
  const files = fs.readdirSync(directory).filter(name => /^lineage-.*-RMX2185-signed\.zip$/.test(name));
  if (files.length !== 1) throw new Error('Expected one signed OTA ZIP.');
  const name = files[0];
  const ota = path.join(directory, name);
  const checksum = fs.readFileSync(`${ota}.sha256`, 'utf8').trim();
  const hash = createHash('sha256');
  for await (const chunk of fs.createReadStream(ota)) hash.update(chunk);
  if (checksum !== `${hash.digest('hex')}  ${name}`) {
    throw new Error('OTA checksum mismatch.');
  }
  const assets = [name, `${name}.sha256`].map(name => {
    const file = path.join(directory, name);
    const size = fs.statSync(file).size;
    if (!size) throw new Error(`Empty release asset: ${name}`);
    return {name, file, size};
  });
  const repos = github.rest.repos;
  const {data: release} = await repos.createRelease({
    ...context.repo,
    tag_name: `lineage-18.1-RMX2185-${process.env.GITHUB_RUN_ID}-${process.env.GITHUB_RUN_ATTEMPT}`,
    target_commitish: context.sha,
    name: `LineageOS 18.1 RMX2185 — ${new Date().toISOString().slice(0, 10)}`,
    body: 'Experimental Android 11 build. Signed using the configured keys; boot/flash testing is not performed by this workflow. Default keys come from a public repository and are not private production keys.',
    draft: true,
    prerelease: false,
  });
  // Keep partial uploads private; publish only after both assets are present.
  for (const asset of assets) {
    const stream = fs.createReadStream(asset.file);
    try {
      await repos.uploadReleaseAsset({
        ...context.repo,
        release_id: release.id,
        name: asset.name,
        headers: {
          'content-type': asset.name.endsWith('.zip') ? 'application/zip' : 'text/plain',
          'content-length': asset.size,
        },
        data: stream,
      });
    } finally {
      stream.destroy();
      await finished(stream, {cleanup: true}).catch(() => {});
    }
  }
  const uploaded = await github.paginate(repos.listReleaseAssets, {
    ...context.repo, release_id: release.id, per_page: 100,
  });
  if (!assets.every(asset => uploaded.some(item =>
    item.name === asset.name && item.size === asset.size && item.state === 'uploaded'))) {
    throw new Error('Release assets incomplete; release remains a draft.');
  }
  await repos.updateRelease({...context.repo, release_id: release.id, draft: false});
  const {data: published} = await repos.getRelease({...context.repo, release_id: release.id});
  if (published.draft) throw new Error('Release was not published.');
  core.info(`Release: ${published.html_url}`);
};
