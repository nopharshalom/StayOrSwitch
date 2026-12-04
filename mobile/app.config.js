// Personal Team provisioning supports the offline preview without APNs.
module.exports = ({ config }) => {
  const environment = process.env.STAYORSWITCH_APNS_ENVIRONMENT;
  if (environment && !['development', 'production'].includes(environment)) {
    throw new Error('STAYORSWITCH_APNS_ENVIRONMENT must be development or production.');
  }

  const localPilot = process.env.STAYORSWITCH_LOCAL_PILOT === '1';
  return {
    ...config,
    extra: { ...config.extra, controlledAPNsEnvironment: environment || null },
    ios: {
      ...config.ios,
      ...(localPilot ? {
        infoPlist: {
          ...config.ios?.infoPlist,
          NSLocalNetworkUsageDescription: 'Connect to your StayOrSwitch pilot server on this network.',
        },
      } : {}),
      bundleIdentifier: process.env.STAYORSWITCH_IOS_BUNDLE_ID || config.ios.bundleIdentifier,
    },
    plugins: [
      ...config.plugins,
      './plugins/with-demo-notifications',
      './plugins/with-trip-location',
      ...(process.env.STAYORSWITCH_STANDARD_NOTIFICATIONS === '1' ? [] : ['./plugins/with-recommendation-content']),
      ['expo-notifications', { enableRemoteNotifications: Boolean(environment), mode: environment }],
    ],
  };
};
