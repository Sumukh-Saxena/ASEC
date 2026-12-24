/* eslint-env jest */

jest.mock('react-native-keychain', () => ({
  __esModule: true,
  setGenericPassword: jest.fn(async () => ({
    service: 'com.asec.app.session',
    storage: 'test',
  })),
  getGenericPassword: jest.fn(async () => false),
  resetGenericPassword: jest.fn(async () => true),
}));

jest.mock('@react-native-firebase/auth', () => ({
  __esModule: true,
  getAuth: jest.fn(() => ({})),
  GoogleAuthProvider: {
    credential: jest.fn((token) => ({ providerId: 'google.com', token })),
  },
  signInWithCredential: jest.fn(async () => ({
    user: { getIdToken: jest.fn(async () => 'mock-firebase-id-token') },
  })),
}));

jest.mock('@react-native-google-signin/google-signin', () => ({
  __esModule: true,
  GoogleSignin: {
    configure: jest.fn(),
    hasPlayServices: jest.fn(async () => true),
    signIn: jest.fn(async () => ({ data: { idToken: 'mock-google-id-token' } })),
  },
}));
