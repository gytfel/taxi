@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>nul || (echo Install Node.js LTS first: https://nodejs.org & pause & exit /b 1)
if not exist "mobile\package.json" (
  call npx --yes create-expo-app@latest mobile --template blank --yes
  if errorlevel 1 goto fail
)
copy /y App.js mobile\App.js >nul
copy /y DriverApp.js mobile\DriverApp.js >nul
copy /y pricing.js mobile\pricing.js >nul
copy /y location.js mobile\location.js >nul
copy /y geocoder.js mobile\geocoder.js >nul
copy /y usePassengerLocation.js mobile\usePassengerLocation.js >nul
cd mobile
node -e "const fs=require('fs');const a=JSON.parse(fs.readFileSync('app.json','utf8'));a.expo.name='CryptoRide';a.expo.slug='cryptoride';a.expo.plugins=(a.expo.plugins||[]).filter(p=>(Array.isArray(p)?p[0]:p)!=='expo-location');a.expo.plugins.push(['expo-location',{locationWhenInUsePermission:'CryptoRide uses your location to show your position on the map.',isIosBackgroundLocationEnabled:false,isAndroidBackgroundLocationEnabled:false,isAndroidForegroundServiceEnabled:false}]);fs.writeFileSync('app.json',JSON.stringify(a,null,2));"
if errorlevel 1 goto fail
call npx expo install react-native-maps expo-crypto expo-secure-store expo-location
if errorlevel 1 goto fail
call npx expo start
exit /b %errorlevel%
:fail
echo Setup failed. See the error above.
pause
exit /b 1
