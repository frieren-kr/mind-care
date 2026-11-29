import { Tabs } from 'expo-router';
import { SymbolView, type SymbolViewProps } from 'expo-symbols';
import { StyleSheet, Text, View, type ColorValue } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ThemedText } from '@/components/themed-text';
import { FontFamily, Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import { todayLabel } from '@/utils/date';

/**
 * 탭 아이콘. 지금 있는 탭은 먹색 알약 바탕 + 흰 아이콘으로 칠해서 다른 탭과 한눈에 구분한다
 * (색만 조금 다르면 구분이 어렵다는 의견, 11/21 주현 님)
 */
function TabIconView({ name, color, focused }: { name: SymbolViewProps['name']; color: ColorValue; focused: boolean }) {
  const theme = useTheme();
  return (
    <View style={[styles.pill, focused && { backgroundColor: theme.primary }]}>
      <SymbolView name={name} tintColor={focused ? theme.onPrimary : color} size={24} />
    </View>
  );
}

// 아이콘: iOS는 SF Symbols, Android·웹은 Material Symbols 이름
const TabIcon = (name: SymbolViewProps['name']) =>
  function Icon({ color, focused }: { color: ColorValue; focused: boolean }) {
    return <TabIconView name={name} color={color} focused={focused} />;
  };

/** 탭 이름: 지금 탭은 굵은 먹색, 나머지는 보통 굵기 회색 */
function TabLabel({ focused, color, children }: { focused: boolean; color: ColorValue; children: string }) {
  return (
    <Text style={[styles.label, { color, fontFamily: focused ? FontFamily.bold : FontFamily.regular }]}>{children}</Text>
  );
}

/** 홈 머리글 오른쪽 날짜: '11월 23일 월요일' */
function HeaderDate() {
  return (
    <ThemedText type="small" themeColor="textSecondary" style={styles.headerDate}>
      {todayLabel()}
    </ThemedText>
  );
}

/** 머리글 높이 (상태 표시줄 제외) */
const HEADER_HEIGHT = 52;

export default function TabLayout() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        tabBarActiveTintColor: theme.primary,
        tabBarInactiveTintColor: theme.textSecondary,
        tabBarLabel: TabLabel,
        // 기본 높이에는 26px 아이콘 + 13px 글자가 다 들어가지 않아 글자 아래쪽이 잘린다.
        // 높이를 직접 주면 하단 시스템 영역(insets.bottom)이 빠지므로 같이 더한다
        // 신문 지면 테마: 탭바·머리글도 종이색 바탕, 탭바 위는 먹색 선
        tabBarStyle: {
          backgroundColor: theme.background,
          borderTopColor: theme.rule,
          borderTopWidth: 1,
          height: 68 + insets.bottom,
          paddingTop: Spacing.one,
          paddingBottom: Spacing.two + insets.bottom,
        },
        // 머리글은 얇게 (기본 64 → 52, 휴대폰 위쪽 상태 표시줄 높이는 따로 더한다) — 화면을 넓게 쓰자는 의견 (11/23 주현 님)
        headerStyle: { backgroundColor: theme.background, height: HEADER_HEIGHT + insets.top },
        headerShadowVisible: false,
        headerTintColor: theme.text,
        // 화면 이름은 '논문 상세' 같은 다른 화면 머리글과 같은 Pretendard Bold (명조는 기사 제목에만)
        headerTitleStyle: { fontSize: 18, fontFamily: FontFamily.bold },
        sceneStyle: { backgroundColor: theme.background },
      }}>
      <Tabs.Screen
        name="index"
        options={{
          title: '홈',
          headerTitle: '마인드 케어',
          // 오늘 날짜는 홈 머리글 오른쪽에 (본문의 날짜 줄·인사말은 뺐다, 11/23 주현 님)
          headerRight: HeaderDate,
          tabBarIcon: TabIcon({ ios: 'house.fill', android: 'home', web: 'home' }),
        }}
      />
      <Tabs.Screen
        name="feed"
        options={{
          title: '피드',
          headerTitle: '맞춤 연구',
          tabBarIcon: TabIcon({ ios: 'newspaper.fill', android: 'newspaper', web: 'newspaper' }),
        }}
      />
      {/* 자가점검은 자주 하지 않아 탭에서 빼고 홈 아래 한 줄로 (app/check.tsx), 그 자리에 돌봄 기록 달력 (11/23) */}
      <Tabs.Screen
        name="care"
        options={{
          title: '기록',
          headerTitle: '돌봄 기록',
          tabBarIcon: TabIcon({ ios: 'calendar', android: 'calendar_month', web: 'calendar_month' }),
        }}
      />
      <Tabs.Screen
        name="chat"
        options={{
          title: '챗봇',
          headerTitle: '마인드 케어에게 묻기',
          tabBarIcon: TabIcon({
            ios: 'bubble.left.and.bubble.right.fill',
            android: 'chat',
            web: 'chat',
          }),
        }}
      />
      <Tabs.Screen
        name="my"
        options={{
          title: '내 정보',
          tabBarIcon: TabIcon({ ios: 'person.crop.circle', android: 'person', web: 'person' }),
        }}
      />
    </Tabs>
  );
}

const styles = StyleSheet.create({
  // 머티리얼 3 내비게이션 바의 '선택 표시'와 같은 크기 (아이콘 24 + 위아래 4)
  pill: {
    width: 56,
    height: 32,
    borderRadius: Radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerDate: {
    marginRight: Spacing.three,
  },
  label: {
    fontSize: 13,
    lineHeight: 18,
    marginTop: Spacing.half,
  },
});
