'use strict';

const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const target = path.join(root, 'src', 'config.local.ts');
const generatedTarget = path.join(root, 'src', 'config.generated.ts');
const example = path.join(root, 'src', 'config.local.example.ts');
const profile = process.env.ASEC_ANDROID_CONFIG;
const release = process.argv.includes('--release');

if (profile) {
  const settings = JSON.parse(fs.readFileSync(profile, 'utf8'));
  if (settings.testing === true) {
    if (release || settings.apiBaseUrl !== 'http://localhost:8765') {
      throw new Error('Testing settings require a debug build and localhost:8765.');
    }
  } else {
    const url = new URL(settings.apiBaseUrl);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
        typeof settings.googleWebClientId !== 'string' ||
        !settings.googleWebClientId.endsWith('.apps.googleusercontent.com') ||
        typeof settings.googleServicesPath !== 'string' || !settings.firebaseProjectId) {
      throw new Error('Deployed Android settings require HTTPS and Firebase configuration.');
    }
    const firebase = JSON.parse(fs.readFileSync(settings.googleServicesPath, 'utf8'));
    const android = firebase.client?.find(
      (client) => client.client_info?.android_client_info?.package_name === 'com.asec.app',
    );
    if (firebase.project_info?.project_id !== settings.firebaseProjectId ||
        !android?.oauth_client?.some(
          (client) => client.client_type === 3 && client.client_id === settings.googleWebClientId,
        )) {
      throw new Error('Android Firebase configuration does not match the profile.');
    }
  }
  const publicSettings = settings.testing === true
    ? { apiBaseUrl: settings.apiBaseUrl, testing: true, festivalName: settings.festivalName,
        festivalId: settings.festivalId, identities: settings.identities }
    : { apiBaseUrl: settings.apiBaseUrl, googleWebClientId: settings.googleWebClientId };
  const generated = `// Generated from ASEC_ANDROID_CONFIG.\n` +
    `export const ANDROID_SETTINGS = ${JSON.stringify(publicSettings, null, 2)};\n` +
    'export const API_BASE_URL = ANDROID_SETTINGS.apiBaseUrl;\n';
  if (!fs.existsSync(generatedTarget) || fs.readFileSync(generatedTarget, 'utf8') !== generated) {
    fs.writeFileSync(generatedTarget, generated);
  }
} else if (release) {
  throw new Error('Release builds require ASEC_ANDROID_CONFIG from a deployed profile.');
} else if (!fs.existsSync(generatedTarget)) {
  fs.writeFileSync(generatedTarget, 'export const ANDROID_SETTINGS = undefined;\n');
}

if (!fs.existsSync(target)) {
  fs.copyFileSync(example, target);
  console.log('Created src/config.local.ts from src/config.local.example.ts');
}
