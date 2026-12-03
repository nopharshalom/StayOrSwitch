const { withInfoPlist } = require('expo/config-plugins');

module.exports = function withTripLocation(config) {
  return withInfoPlist(config, (mod) => {
    const modes = Array.isArray(mod.modResults.UIBackgroundModes) ? mod.modResults.UIBackgroundModes : [];
    if (!modes.includes('location')) {
      mod.modResults.UIBackgroundModes = [...modes, 'location'];
    }
    return mod;
  });
};
