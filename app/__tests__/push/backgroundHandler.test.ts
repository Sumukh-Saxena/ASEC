

jest.mock('@react-native-firebase/app', () => ({
  __esModule: true,
  getApp: jest.fn(() => ({ name: '[DEFAULT]' })),
}));

jest.mock('@react-native-firebase/messaging', () => {
  const setBackgroundMessageHandler = jest.fn();
  const getMessaging = jest.fn(() => ({ setBackgroundMessageHandler }));
  return { __esModule: true, getMessaging, setBackgroundMessageHandler };
});

describe('push background handler', () => {
  it('registers once and does not read the message', async () => {

    const firebaseMessaging = require('@react-native-firebase/messaging');

    const { registerBackgroundHandler } = require('../../src/push/backgroundHandler');

    registerBackgroundHandler();
    registerBackgroundHandler();

    expect(firebaseMessaging.getMessaging).toHaveBeenCalledTimes(1);
    const instance = firebaseMessaging.getMessaging.mock.results[0].value;
    expect(instance.setBackgroundMessageHandler).toHaveBeenCalledTimes(1);

    const handler = instance.setBackgroundMessageHandler.mock.calls[0][0];
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map(
      (method) => jest.spyOn(console, method).mockImplementation(() => {}),
    );
    const message = {
      notification: { title: 'private-title', body: 'private-body' },
      data: { deep_link: 'private-deep-link' },
    };
    await expect(handler(message)).resolves.toBeUndefined();
    const printed = spies
      .flatMap((spy) => spy.mock.calls.flat())
      .join(' ');
    expect(printed).not.toContain('private-title');
    expect(printed).not.toContain('private-body');
    expect(printed).not.toContain('private-deep-link');
    spies.forEach((spy) => spy.mockRestore());
  });

  it('is a no-op, not a crash, when Firebase is not configured', () => {
    jest.resetModules();
    jest.doMock('@react-native-firebase/app', () => ({
      __esModule: true,
      getApp: jest.fn(() => {
        throw new Error("No Firebase App '[DEFAULT]' has been created");
      }),
    }));
    jest.doMock('@react-native-firebase/messaging', () => ({
      __esModule: true,
      getMessaging: jest.fn(),
    }));

    const { registerBackgroundHandler } = require('../../src/push/backgroundHandler');

    expect(() => registerBackgroundHandler()).not.toThrow();
  });

  it('index.js registers the background handler before the app component', () => {
    const fs = jest.requireActual('fs') as {
      readFileSync(file: string, encoding: 'utf8'): string;
    };
    const source = fs.readFileSync('index.js', 'utf8');
    const handlerAt = source.indexOf('registerBackgroundHandler');
    const appAt = source.indexOf('AppRegistry.registerComponent');
    expect(handlerAt).toBeGreaterThanOrEqual(0);
    expect(appAt).toBeGreaterThanOrEqual(0);
    expect(handlerAt).toBeLessThan(appAt);
  });
});
