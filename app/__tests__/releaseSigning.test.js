const fs = require('fs');

describe('Android release instructions', () => {
  const packageJson = JSON.parse(fs.readFileSync('package.json', 'utf8'));
  const releaseGuide = fs.readFileSync('../docs/RELEASE.md', 'utf8');

  it('build helper initializes local config and invokes the release Gradle task', () => {
    expect(packageJson.scripts['build:android:release']).toMatch(
      /ensure-local-config\.js.*assembleRelease/,
    );
  });

  it('normalizes Metro root when Gradle launches through a Windows drive alias', () => {
    const metroConfig = fs.readFileSync('metro.config.js', 'utf8');
    expect(metroConfig).toMatch(/realpathSync\.native\(__dirname\)/);
    expect(metroConfig).toMatch(/projectRoot/);
    expect(metroConfig).toMatch(/const watchFolders =.*__dirname/);
  });

  it('documents prompted key creation and the loss/reinstall warning', () => {
    expect(releaseGuide).toMatch(/keytool -genkeypair/);
    expect(releaseGuide).toMatch(/prompts for passwords because none are passed on the command line/i);
    expect(releaseGuide).toMatch(/signing key is lost[\s\S]*uninstall and reinstall/i);
  });
});
