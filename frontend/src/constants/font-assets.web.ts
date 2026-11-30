import { FontDisplay } from 'expo-font';

import { FontFamily } from '@/constants/theme';

/**
 * 웹 글꼴: 한글 2,350자 + 영문·숫자·기호만 남긴 woff2 (scripts/subset-fonts.py로 만든다).
 * 원본 otf/ttf 합계 7.4MB → 약 950KB (11/30, 첫 화면 로딩이 길다는 의견 — 주현 님).
 * 2,350자에 없는 드문 글자는 그 글자만 기기 기본 글꼴로 보인다.
 * display: swap — 글꼴이 오기 전에는 기본 글꼴로 먼저 보여 주고, 도착하면 바꾼다.
 */
/* eslint-disable @typescript-eslint/no-require-imports -- 글꼴은 Metro 자산 require로만 불러올 수 있다 (lint 기본 허용 목록에 woff2가 없음) */
const files = {
  [FontFamily.regular]: require('@/assets/fonts/web/Pretendard-Regular.woff2'),
  [FontFamily.semibold]: require('@/assets/fonts/web/Pretendard-SemiBold.woff2'),
  [FontFamily.bold]: require('@/assets/fonts/web/Pretendard-Bold.woff2'),
  [FontFamily.serif]: require('@/assets/fonts/web/NanumMyeongjo-Bold.woff2'),
};
/* eslint-enable @typescript-eslint/no-require-imports */

export const FontAssets = Object.fromEntries(
  Object.entries(files).map(([name, uri]) => [name, { uri, display: FontDisplay.SWAP }]),
);

/** 웹은 글꼴을 기다리지 않고 바로 화면을 연다 (기다리면 첫 화면이 그만큼 늦다) */
export const WAIT_FOR_FONTS = false;
