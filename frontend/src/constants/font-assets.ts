import { FontFamily } from '@/constants/theme';

/**
 * 앱(iOS·Android) 글꼴 파일. 웹은 font-assets.web.ts (한글 2,350자만 남긴 woff2)를 쓴다.
 * Pretendard·나눔명조 모두 SIL OFL 1.1 (assets/fonts의 LICENSE 파일).
 */
export const FontAssets = {
  [FontFamily.regular]: require('@/assets/fonts/Pretendard-Regular.otf'),
  [FontFamily.semibold]: require('@/assets/fonts/Pretendard-SemiBold.otf'),
  [FontFamily.bold]: require('@/assets/fonts/Pretendard-Bold.otf'),
  [FontFamily.serif]: require('@/assets/fonts/NanumMyeongjo-Bold.ttf'),
};

/** 앱은 글꼴을 다 받은 뒤 첫 화면을 연다 (시스템 글꼴로 잠깐 보였다 바뀌는 것 방지). 파일이 앱 안에 있어 빠르다 */
export const WAIT_FOR_FONTS = true;
