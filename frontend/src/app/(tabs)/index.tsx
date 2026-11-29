import { router, useFocusEffect } from 'expo-router';
import { SymbolView } from 'expo-symbols';
import { useCallback, useRef } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { currentUserId, getRecommendations, getUserProfile } from '@/api';
import { PaperCard } from '@/components/paper-card';
import { SkeletonPaperCard } from '@/components/skeleton';
import { ThemedText } from '@/components/themed-text';
import { TodayCare } from '@/components/today-care';
import { DoubleRule, ErrorView, Screen, SectionLabel } from '@/components/ui';
import { MinTouch, Spacing } from '@/constants/theme';
import { useApi } from '@/hooks/use-api';
import { useTheme } from '@/hooks/use-theme';
import { feedCaption } from '@/utils/feed';

/**
 * 자가점검 한 줄. 자주 하지 않아 탭에서 빼고 홈 맨 아래에 둔다.
 * (탭에 있는 기능의 바로가기 4칸은 탭과 겹쳐서 뺐다, 11/23 주현 님)
 */
function SelfCheckRow() {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="인지기능 자가점검, 15문항 5분"
      onPress={() => router.push('/check')}
      style={({ pressed }) => [
        styles.checkRow,
        { borderColor: theme.rule },
        pressed && { backgroundColor: theme.backgroundSelected },
      ]}>
      <SymbolView name={{ ios: 'brain.head.profile', android: 'psychology', web: 'psychology' }} tintColor={theme.text} size={26} />
      <View style={styles.flex}>
        <ThemedText type="bold">인지기능 자가점검</ThemedText>
        <ThemedText type="small" themeColor="textSecondary">
          15문항 · 5분 · 한 달에 한 번 권해요
        </ThemedText>
      </View>
      <ThemedText type="bold" aria-hidden>
        ›
      </ThemedText>
    </Pressable>
  );
}

export default function HomeScreen() {
  const theme = useTheme();
  const loadProfile = useCallback(() => getUserProfile(currentUserId()), []);
  const profile = useApi(loadProfile);
  // 피드 탭과 같은 추천. AI 결과는 서버에 저장돼 있어(기본 3일) 다시 만들지 않는다
  const loadFeed = useCallback(() => getRecommendations(currentUserId()), []);
  const feed = useApi(loadFeed);
  // 자가점검 저장·진료 기록 뒤 홈으로 돌아오면 '오늘의 돌봄'을 새로 (처음 열 때는 useApi가 이미 불러온다)
  const firstFocus = useRef(true);
  const reloadProfile = profile.reload;
  useFocusEffect(
    useCallback(() => {
      if (firstFocus.current) {
        firstFocus.current = false;
        return;
      }
      reloadProfile();
    }, [reloadProfile]),
  );

  const reloadAll = () => {
    profile.reload();
    feed.reload();
  };

  const me = profile.data;
  const top = feed.data?.items[0];
  const count = feed.data?.items.length ?? 0;

  return (
    <Screen refreshing={(profile.loading && me !== null) || (feed.loading && feed.data !== null)} onRefresh={reloadAll}>
      {/* 신문 1면 이중선. 날짜는 머리글 오른쪽, 인사말은 뺐다 (11/23) */}
      <DoubleRule />
      {profile.error ? <ErrorView message={profile.error.message} onRetry={() => profile.reload()} /> : null}

      {/* 매일 하는 돌봄이 먼저, 그 아래 맞춤 연구 */}
      {me ? <TodayCare patients={me.patients} /> : null}

      <View style={styles.section}>
        <SectionLabel size="large">오늘의 맞춤 연구</SectionLabel>
        {feed.data ? (
          <ThemedText type="small" themeColor="textSecondary">
            {feedCaption(feed.data)}
          </ThemedText>
        ) : null}
        {feed.loading && feed.data === null ? <SkeletonPaperCard /> : null}
        {feed.error && !profile.error ? (
          <ErrorView message={feed.error.message} onRetry={() => feed.reload()} />
        ) : null}
        {top ? <PaperCard item={top} /> : null}
        {feed.data && count === 0 ? (
          <ThemedText themeColor="textSecondary">아직 추천할 연구를 찾지 못했어요</ThemedText>
        ) : null}
        {count > 1 ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => router.navigate('/feed')}
            style={({ pressed }) => [
              styles.moreRow,
              { borderColor: theme.rule },
              pressed && { backgroundColor: theme.backgroundSelected },
            ]}>
            <ThemedText type="bold">추천 연구 {count}편 모두 보기</ThemedText>
            <ThemedText type="bold" aria-hidden>
              ›
            </ThemedText>
          </Pressable>
        ) : null}
      </View>

      <SelfCheckRow />
    </Screen>
  );
}

const styles = StyleSheet.create({
  section: {
    gap: Spacing.two,
  },
  flex: {
    flex: 1,
  },
  moreRow: {
    minHeight: MinTouch,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderTopWidth: 1,
    borderBottomWidth: 1,
  },
  checkRow: {
    minHeight: MinTouch + Spacing.four,
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three,
    borderTopWidth: 1,
    paddingVertical: Spacing.three,
  },
});
