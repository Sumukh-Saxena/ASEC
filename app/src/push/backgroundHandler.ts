/**
 * The Firebase background message handler.
 *
 * The package requires this to be registered once, before
 * `AppRegistry.registerComponent`, so a data-only message arriving while the
 * app is in the background is delivered to JS instead of being dropped.
 *
 * The handler deliberately does nothing with the message: no logging, no
 * storage, no navigation. Notification content is untrusted data and the inbox
 * is the guaranteed channel. A missing Firebase configuration is a no-op.
 */

let registered = false;

export function registerBackgroundHandler(): void {
  if (registered) {
    return;
  }
  try {
    // Required lazily so importing the app entry never touches the native
    // module when Firebase is not configured.
    const { getApp } = require('@react-native-firebase/app');
    const { getMessaging } = require('@react-native-firebase/messaging');

    const app = getApp();
    const messaging = getMessaging(app);
    messaging.setBackgroundMessageHandler(async () => {
      // Intentionally empty: message content is never read, logged or stored.
    });
    registered = true;
  } catch {
    // No Firebase app / no Google services: background push is unavailable and
    // the inbox still delivers everything the user needs.
  }
}
