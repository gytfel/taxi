@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>nul || (echo Install Node.js LTS first: https://nodejs.org & pause & exit /b 1)
if not exist "mobile\package.json" (
  call npx --yes create-expo-app@latest mobile --template blank --yes
  if errorlevel 1 goto fail
)
copy /y App.js mobile\App.js >nul
copy /y pricing.js mobile\pricing.js >nul
cd mobile
node -e "const fs=require('fs');const a=JSON.parse(fs.readFileSync('app.json','utf8'));a.expo.name='CryptoRide';a.expo.slug='cryptoride';fs.writeFileSync('app.json',JSON.stringify(a,null,2));"
if errorlevel 1 goto fail
call npx expo install react-native-maps expo-crypto expo-secure-store
if errorlevel 1 goto fail
call npx expo start
exit /b %errorlevel%
:fail
echo Setup failed. See the error above.
pause
exit /b 1
