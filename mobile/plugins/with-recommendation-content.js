const fs = require('node:fs');
const path = require('node:path');
const { withXcodeProject } = require('expo/config-plugins');

const targetName = 'RecommendationContent';

module.exports = function withRecommendationContent(config) {
  const bundleId = `${config.ios.bundleIdentifier}.${targetName}`;
  config.extra ??= {};
  config.extra.eas ??= {};
  config.extra.eas.build ??= {};
  config.extra.eas.build.experimental ??= {};
  const experimental = config.extra.eas.build.experimental;
  experimental.ios ??= {};
  const extensions = experimental.ios.appExtensions ?? [];
  experimental.ios.appExtensions = [
    ...extensions.filter((extension) => extension.targetName !== targetName),
    { targetName, bundleIdentifier: bundleId, entitlements: {} },
  ];

  return withXcodeProject(config, (mod) => {
    const project = mod.modResults;
    const root = mod.modRequest.platformProjectRoot;
    fs.cpSync(path.join(__dirname, 'recommendation-content'), path.join(root, targetName), { recursive: true });

    const host = project.getFirstTarget();
    const existing = Object.entries(project.pbxNativeTargetSection())
      .find(([, target]) => target?.name?.replaceAll('"', '') === targetName);
    let target;
    if (existing) {
      const [uuid, pbxNativeTarget] = existing;
      target = { uuid, pbxNativeTarget };
      addStoryboard(project, uuid, project.findPBXGroupKey({ name: targetName, path: targetName }));
    } else {
      target = project.addTarget(targetName, 'app_extension', targetName, bundleId);
      project.addBuildPhase([], 'PBXSourcesBuildPhase', 'Sources', target.uuid);
      const group = project.addPbxGroup(['Info.plist'], targetName, targetName);
      project.addToPbxGroup(group.uuid, project.getFirstProject().firstProject.mainGroup);
      project.addSourceFile('RecommendationViewController.swift', { target: target.uuid }, group.uuid);
      addStoryboard(project, target.uuid, group.uuid);
    }

    const configurationLists = project.hash.project.objects.XCConfigurationList;
    const settings = project.pbxXCBuildConfigurationSection();
    const hostSettings = configurationLists[host.firstTarget.buildConfigurationList].buildConfigurations
      .map(({ value }) => settings[value]);
    for (const { value } of configurationLists[target.pbxNativeTarget.buildConfigurationList].buildConfigurations) {
      const extension = settings[value];
      const app = hostSettings.find(({ name }) => name === extension.name).buildSettings;
      Object.assign(extension.buildSettings, {
        INFOPLIST_FILE: `${targetName}/Info.plist`,
        APPLICATION_EXTENSION_API_ONLY: 'YES',
        CODE_SIGN_STYLE: 'Automatic',
        SWIFT_VERSION: '5.0',
        // ExtensionKit looks up the notification context class at runtime.
        OTHER_LDFLAGS: '"$(inherited) -framework UserNotifications -Wl,-needed_framework,UserNotificationsUI"',
        IPHONEOS_DEPLOYMENT_TARGET: app.IPHONEOS_DEPLOYMENT_TARGET,
        TARGETED_DEVICE_FAMILY: app.TARGETED_DEVICE_FAMILY,
        MARKETING_VERSION: app.MARKETING_VERSION ?? mod.version,
        CURRENT_PROJECT_VERSION: app.CURRENT_PROJECT_VERSION ?? mod.ios.buildNumber ?? '1',
      });
      if (app.DEVELOPMENT_TEAM) extension.buildSettings.DEVELOPMENT_TEAM = app.DEVELOPMENT_TEAM;
    }
    return mod;
  });
};

function addStoryboard(project, target, group) {
  const existing = project.hasFile('MainInterface.storyboard');
  if (existing) {
    existing.lastKnownFileType = 'file.storyboard';
    return;
  }
  project.addBuildPhase([], 'PBXResourcesBuildPhase', 'Resources', target);
  project.addResourceFile('MainInterface.storyboard', { target, lastKnownFileType: 'file.storyboard' }, group);
}
