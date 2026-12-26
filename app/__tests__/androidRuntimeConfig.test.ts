import { getAndroidRuntimeConfig } from '../src/config';

describe('Android testing transport', () => {
  const sandbox = {
    apiBaseUrl: 'http://localhost:8765',
    testing: true,
    identities: [{ rollNumber: 'fake-1', name: 'Synthetic', role: 'Admin', verticals: [] }],
  };

  it('permits the explicitly configured sandbox only in debug builds', () => {
    expect(getAndroidRuntimeConfig(sandbox, true)).toMatchObject(sandbox);
    expect(getAndroidRuntimeConfig(sandbox, false)).toMatchObject({
      testing: false,
      apiBaseUrl: 'https://api.invalid.example',
      identities: [],
    });
  });

  it.each(['http://localhost:8000', 'http://localhost:8765/', 'http://10.0.2.2:8765']) (
    'refuses other cleartext addresses, including %s',
    (apiBaseUrl) => {
      expect(getAndroidRuntimeConfig({ ...sandbox, apiBaseUrl }, true)).toMatchObject({
        testing: false,
        apiBaseUrl: 'https://api.invalid.example',
        identities: [],
      });
    },
  );

  it('does not infer testing from a URL alone', () => {
    expect(getAndroidRuntimeConfig({ apiBaseUrl: sandbox.apiBaseUrl }, true).testing).toBe(false);
  });
});
