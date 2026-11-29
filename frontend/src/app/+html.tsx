import { ScrollViewStyleReset } from 'expo-router/html';
import type { PropsWithChildren } from 'react';

/**
 * 웹 화면의 HTML 뼈대 (웹에서만 쓰인다). 기본값은 lang="en"이라 크롬이 "영어 페이지를 번역할까요?"를 띄워서
 * 한국어로 지정한다 (11/7 휴대폰 크롬 테스트에서 발견).
 *
 * 홈 화면에 추가 (11/23): 사파리 '공유 → 홈 화면에 추가' / 크롬 '홈 화면에 추가'로 아이콘을 만들면
 * 주소창 없이 화면 전체를 쓰는 앱처럼 열린다 (public/manifest.json + apple-mobile-web-app-*).
 * viewport-fit=cover로 노치·홈 표시줄 영역까지 그리고, 그 여백은 react-native-safe-area-context가 비켜 준다.
 */
export default function Root({ children }: PropsWithChildren) {
  return (
    <html lang="ko">
      <head>
        <meta charSet="utf-8" />
        <meta httpEquiv="X-UA-Compatible" content="IE=edge" />
        <meta name="viewport" content="width=device-width, initial-scale=1, shrink-to-fit=no, viewport-fit=cover" />
        <title>마인드 케어</title>
        {/* 팀 서버는 / 전체에 기본 인증이 걸려 있어 manifest도 인증 정보를 실어 받는다 */}
        <link rel="manifest" href="/manifest.json" crossOrigin="use-credentials" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-title" content="마인드 케어" />
        <meta name="apple-mobile-web-app-status-bar-style" content="default" />
        <meta name="theme-color" content="#FAF8F4" media="(prefers-color-scheme: light)" />
        <meta name="theme-color" content="#171614" media="(prefers-color-scheme: dark)" />
        {/* 웹에서 ScrollView가 화면 전체를 쓰도록 body 스크롤을 끈다 (expo-router 기본 설정과 같다) */}
        <ScrollViewStyleReset />
      </head>
      <body>{children}</body>
    </html>
  );
}
