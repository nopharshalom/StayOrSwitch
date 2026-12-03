Pod::Spec.new do |s|
  s.name = 'TripLocation'
  s.version = '1.0.0'
  s.summary = 'Trip-scoped Core Location observation buffering and upload for StayOrSwitch'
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
