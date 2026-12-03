// Personal Team provisioning supports the offline preview without APNs.
module.exports = ({ config }) => {
  const environment = process.env.STAYORSWITCH_APNS_ENVIRONMENT;
  if (environment && !['development', 'production'].includes(environment)) {
    throw new Error('STAYORSWITCH_APNS_ENVIRONMENT must be development or production.');
  }

  return {
    ...config,
    ios: {
      ...config.ios,
      bundleIdentifier: process.env.STAYORSWITCH_IOS_BUNDLE_ID || config.ios.bundleIdentifier,
    },
    android: {
      ...config.android,
      package: process.env.STAYORSWITCH_ANDROID_PACKAGE || config.android.package,
    },
    plugins: [
      ...config.plugins,
      './plugins/with-demo-notifications',
      ...(process.env.STAYORSWITCH_STANDARD_NOTIFICATIONS === '1' ? [] : ['./plugins/with-recommendation-content']),
      ['expo-notifications', { enableRemoteNotifications: Boolean(environment), mode: environment }],
    ],
  };
};
