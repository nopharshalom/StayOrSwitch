const fs = require('node:fs');
const path = require('node:path');
const { IOSConfig, withAppDelegate, withDangerousMod } = require('expo/config-plugins');

function insertOnce(source, anchor, replacement, marker) {
  if (source.includes(marker)) return source;
  if (!source.includes(anchor)) throw new Error(`Unexpected Expo iOS template near ${anchor}`);
  return source.replace(anchor, replacement);
}

module.exports = function withDemoNotifications(config) {
  config = withAppDelegate(config, (mod) => {
    mod.modResults.contents = mod.modResults.contents.replace(/^import DemoDecisions$/m, 'internal import DemoDecisions');
    mod.modResults.contents = insertOnce(mod.modResults.contents, 'import React\n',
      'internal import DemoDecisions\nimport React\n', 'internal import DemoDecisions');
    mod.modResults.contents = insertOnce(mod.modResults.contents,
      '    return super.application(application, didFinishLaunchingWithOptions: launchOptions)',
      '    let launched = super.application(application, didFinishLaunchingWithOptions: launchOptions)\n' +
      '    DemoDecisions.shared.install()\n    return launched', 'DemoDecisions.shared.install()');
    return mod;
  });
  return withDangerousMod(config, ['ios', (mod) => {
    const { platformProjectRoot } = mod.modRequest;
    const project = IOSConfig.XcodeUtils.getProjectName(mod.modRequest.projectRoot);
    const scene = path.join(platformProjectRoot, project, 'SceneDelegate.swift');
    let contents = fs.readFileSync(scene, 'utf8');
    contents = contents.replace(/^import DemoDecisions$/m, 'internal import DemoDecisions');
    contents = insertOnce(contents, 'internal import Expo',
      'internal import Expo\ninternal import DemoDecisions\nimport UIKit', 'internal import DemoDecisions');
    contents = insertOnce(contents, '  // Extension point for config plugins.', `  override func scene(
    _ scene: UIScene, willConnectTo session: UISceneSession,
    options connectionOptions: UIScene.ConnectionOptions
  ) {
    super.scene(scene, willConnectTo: session, options: connectionOptions)
    if let response = connectionOptions.notificationResponse {
      DemoDecisions.shared.receiveSceneResponse(response)
    }
  }

  override func sceneDidBecomeActive(_ scene: UIScene) {
    super.sceneDidBecomeActive(scene)
    DispatchQueue.main.async { DemoDecisions.shared.openPendingSwitch() }
  }`, 'DemoDecisions.shared.openPendingSwitch()');
    contents = contents.replace(/^    DemoDecisions.shared.openPendingSwitch\(\)$/m,
      '    DispatchQueue.main.async { DemoDecisions.shared.openPendingSwitch() }');
    fs.writeFileSync(scene, contents);
    return mod;
  }]);
};
