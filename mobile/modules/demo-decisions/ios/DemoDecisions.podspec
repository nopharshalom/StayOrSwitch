Pod::Spec.new do |s|
  s.name = 'DemoDecisions'
  s.version = '1.0.0'
  s.summary = 'Native StayOrSwitch demo notification decisions'
  s.homepage = 'https://github.com/nopharshalom/StayOrSwitch'
  s.license = { :type => 'MIT' }
  s.author = 'StayOrSwitch'
  s.source = { :git => s.homepage }
  s.platform = :ios, '16.4'
  s.swift_version = '5.9'
  s.static_framework = true
  s.dependency 'ExpoModulesCore'
  s.source_files = '*.swift'
end
