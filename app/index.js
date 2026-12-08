/**
 * @format
 */

import { AppRegistry } from 'react-native';
import App from './App';
import { name as appName } from './app.json';
import { registerBackgroundHandler } from './src/push/backgroundHandler';

// Must run before the app component is registered (package requirement).
// It is a no-op when Firebase is not configured.
registerBackgroundHandler();

AppRegistry.registerComponent(appName, () => App);
