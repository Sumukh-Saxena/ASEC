const { getDefaultConfig, mergeConfig } = require('@react-native/metro-config');
const projectRoot = require('fs').realpathSync.native(__dirname);
const watchFolders = projectRoot.toLowerCase() === __dirname.toLowerCase() ? [] : [__dirname];

/**
 * Metro configuration
 * https://reactnative.dev/docs/metro
 *
 * @type {import('@react-native/metro-config').MetroConfig}
 */
const config = { projectRoot, watchFolders };

module.exports = mergeConfig(getDefaultConfig(projectRoot), config);
