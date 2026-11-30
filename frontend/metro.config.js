// Metro 설정: Expo 기본값 + 웹 글꼴 용량 줄이기 (11/30, scripts/subset-fonts.py)
const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

// 웹용 글꼴(woff2)을 자산으로 (src/constants/font-assets.web.ts)
if (!config.resolver.assetExts.includes('woff2')) config.resolver.assetExts.push('woff2');

// 탭 아이콘 글꼴: 웹 빌드에서는 원본(944KB) 대신 앱에서 쓰는 아이콘만 남긴 파일(약 2KB)을 쓴다.
// 휴대폰 앱은 원본 그대로. 아이콘을 새로 쓰면 scripts/subset-fonts.py를 다시 돌린다
const ICON_FONT = 'MaterialSymbols_400Regular.ttf';
const ICON_SUBSET = path.join(__dirname, 'assets/fonts/web/MaterialSymbols-subset.woff2');
const defaultResolve = config.resolver.resolveRequest;
config.resolver.resolveRequest = (context, moduleName, platform) => {
  if (platform === 'web' && moduleName.endsWith(ICON_FONT)) {
    return { type: 'assetFiles', filePaths: [ICON_SUBSET] };
  }
  return (defaultResolve ?? context.resolveRequest)(context, moduleName, platform);
};

module.exports = config;
