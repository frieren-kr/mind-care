import { router, useFocusEffect } from 'expo-router';
import { SymbolView, type SymbolViewProps } from 'expo-symbols';
import { useCallback, useRef, useState } from 'react';
import { Pressable, StyleSheet, Switch, View } from 'react-native';

import {
  NAME_MAX_LENGTH,
  currentUserId,
  getPendingVisits,
  getUserProfile,
  logout,
  skipVisit,
  updateFeedSettings,
  updateUserName,
} from '@/api';
import { toApiError } from '@/api/client';
import { ThemedText } from '@/components/themed-text';
import { Button, Card, Chip, ErrorView, LoadingView, Screen, Select, TextField } from '@/components/ui';
import { FEATURES } from '@/constants/features';
import { MinTouch, Radius, Spacing } from '@/constants/theme';
import { useApi } from '@/hooks/use-api';
import { useAuth } from '@/hooks/use-auth';
import { TEXT_SCALES, useTextScale } from '@/hooks/use-text-scale';
import { useResolvedColorScheme, useThemeMode } from '@/hooks/use-theme-mode';
import { useTheme } from '@/hooks/use-theme';
import type { PatientContext } from '@/types';
import { daysFromToday, formatDate } from '@/utils/date';

/** 피드 갱신 주기 선택지 (users.feed_refresh_days, 1~7일, 기본 3일) */
const DEFAULT_REFRESH_DAYS = 3;
const refreshDayOptions = [1, 2, 3, 4, 5, 6, 7].map((days) => ({
  value: days,
  label: days === DEFAULT_REFRESH_DAYS ? `${days}일마다 (기본)` : `${days}일마다`,
}));

const schemeOptions: { value: 'light' | 'dark'; label: string; icon: SymbolViewProps['name'] }[] = [
  { value: 'light', label: '밝게', icon: { ios: 'sun.max', android: 'light_mode', web: 'light_mode' } },
  { value: 'dark', label: '어둡게', icon: { ios: 'moon', android: 'dark_mode', web: 'dark_mode' } },
];

/**
 * 화면 모드: '자동(휴대폰 설정 따르기)' 스위치 + 해·달 아이콘 버튼.
 * 자동이 켜져 있으면 지금 적용된 쪽이 표시되고, 아이콘을 누르면 자동이 꺼지고 그 모드로 고정된다.
 */
function ThemeModeCard() {
  const theme = useTheme();
  const { mode, setMode } = useThemeMode();
  const resolved = useResolvedColorScheme();
  const auto = mode === 'system';

  return (
    <Card>
      <ThemedText type="subtitle">화면 모드</ThemedText>
      <View style={styles.headerRow}>
        <View style={styles.flex}>
          <ThemedText type="bold">자동</ThemedText>
          <ThemedText type="small" themeColor="textSecondary">
            휴대폰의 밝게·어둡게 설정을 따라가요
          </ThemedText>
        </View>
        <Switch
          accessibilityLabel="화면 모드 자동"
          value={auto}
          onValueChange={(on) => setMode(on ? 'system' : resolved)}
          // 꺼진 상태도 어두운 화면에서 보이도록 회색 글자색을 쓴다
          trackColor={{ true: theme.primary, false: theme.textSecondary }}
          thumbColor={theme.backgroundElement}
          // 웹에서 켜진 상태의 손잡이 색
          {...({ activeThumbColor: theme.backgroundElement } as object)}
        />
      </View>
      <View style={styles.headerRow}>
        {schemeOptions.map((o) => {
          const selected = resolved === o.value;
          return (
            <Pressable
              key={o.value}
              accessibilityRole="button"
              accessibilityLabel={`${o.label}${auto ? ' (누르면 자동이 꺼져요)' : ''}`}
              accessibilityState={{ selected }}
              onPress={() => setMode(o.value)}
              style={({ pressed }) => [
                styles.schemeButton,
                {
                  borderColor: selected ? theme.rule : theme.border,
                  borderWidth: selected ? 2 : 1,
                  backgroundColor: pressed ? theme.backgroundSelected : 'transparent',
                },
              ]}>
              <SymbolView name={o.icon} tintColor={selected ? theme.text : theme.textSecondary} size={30} />
              <ThemedText type={selected ? 'bold' : 'default'} themeColor={selected ? 'text' : 'textSecondary'}>
                {o.label}
              </ThemedText>
            </Pressable>
          );
        })}
      </View>
    </Card>
  );
}

/** 누르면 수정 화면으로 가는 한 줄 (약·진료) */
function RecordRow({ title, meta, onPress }: { title: string; meta?: string | null; onPress: () => void }) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title}${meta ? `, ${meta}` : ''}, 수정`}
      onPress={onPress}
      style={({ pressed }) => [
        styles.recordRow,
        { borderTopColor: theme.border },
        pressed && { backgroundColor: theme.backgroundSelected },
      ]}>
      <View style={styles.flex}>
        <ThemedText type="bold">{title}</ThemedText>
        {meta ? (
          <ThemedText type="small" themeColor="textSecondary">
            {meta}
          </ThemedText>
        ) : null}
      </View>
      <ThemedText type="bold" aria-hidden>
        ›
      </ThemedText>
    </Pressable>
  );
}

/** 진료일 옆 표시: 오늘 / D-3 */
function dDay(visitDate: string): string {
  const days = daysFromToday(visitDate);
  return days === 0 ? '오늘' : `D-${days}`;
}

/**
 * 지난 진료 (기록 필요): 날짜가 지났는데 다녀옴·건너뜀 표시가 없는 진료.
 * 그대로 두면 챗봇이 매번 '미방문'으로 설명해서, 여기서 다녀왔어요(기록 화면) / 건너뛰었어요(바로 저장)로 정리한다
 */
function PendingVisits({ context }: { context: PatientContext }) {
  const theme = useTheme();
  const patientId = context.patient.id;
  // context가 바뀌면(내 정보를 다시 불러오면 = 기록 화면에서 돌아오면) 다시 불러온다
  const load = useCallback(() => getPendingVisits(currentUserId(), patientId), [patientId, context]); // eslint-disable-line react-hooks/exhaustive-deps
  const pending = useApi(load);
  const [skipping, setSkipping] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const visits = pending.data ?? [];

  const skip = async (visitId: string) => {
    setSkipping(visitId);
    setError(null);
    try {
      await skipVisit(currentUserId(), patientId, visitId);
      pending.reload();
    } catch (e) {
      setError(toApiError(e).message);
    } finally {
      setSkipping(null);
    }
  };

  if (visits.length === 0 && !error) return null;

  return (
    <View style={styles.recordList}>
      <ThemedText type="smallBold">지난 진료 (기록 필요)</ThemedText>
      <ThemedText type="small" themeColor="textSecondary">
        다녀오셨는지 알려 주시면 챗봇이 진료 기록을 정확히 설명해요.
      </ThemedText>
      {visits.map((v) => (
        <View key={v.id} style={[styles.pendingRow, { borderTopColor: theme.border }]}>
          <ThemedText type="bold">
            {formatDate(v.visit_date)} ({-daysFromToday(v.visit_date)}일 전)
          </ThemedText>
          {v.hospital_name || v.department || v.visit_reason ? (
            <ThemedText type="small" themeColor="textSecondary">
              {[v.hospital_name, v.department, v.visit_reason].filter(Boolean).join(' · ')}
            </ThemedText>
          ) : null}
          <View style={styles.headerRow}>
            <View style={styles.flex}>
              <Button
                label="다녀왔어요"
                variant="secondary"
                disabled={skipping !== null}
                onPress={() =>
                  router.push({ pathname: '/visit/form', params: { patientId, id: v.id, visited: '1' } })
                }
              />
            </View>
            <View style={styles.flex}>
              <Button
                label={skipping === v.id ? '저장 중…' : '건너뛰었어요'}
                variant="secondary"
                disabled={skipping !== null}
                onPress={() => skip(v.id)}
              />
            </View>
          </View>
        </View>
      ))}
      {error ? (
        <ThemedText type="small" accessibilityRole="alert" style={{ color: theme.accent }}>
          {error}
        </ThemedText>
      ) : null}
    </View>
  );
}

/** 이름 줄 오른쪽의 작은 버튼 (옅은 강조 바탕, 챗봇 질문 대상 버튼과 같은 모양) */
function SmallButton({ label, onPress }: { label: string; onPress: () => void }) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      hitSlop={8}
      style={({ pressed }) => [
        styles.smallButton,
        { backgroundColor: pressed ? theme.backgroundSelected : theme.highlight },
      ]}>
      <ThemedText type="smallBold">{label}</ThemedText>
    </Pressable>
  );
}

function PatientCard({ context, index }: { context: PatientContext; index: number }) {
  const { patient, current_medications, upcoming_visits } = context;
  const params = { patientId: patient.id };
  const stage = [patient.dementia_stage, patient.diagnosis_date && `${formatDate(patient.diagnosis_date)} 진단`]
    .filter(Boolean)
    .join(' · ');

  return (
    <Card>
      {/* 정보 수정은 이름 줄 오른쪽 끝으로 (버튼 줄을 하나로 줄이려고, 11/30 주현 님) */}
      <View style={styles.headerRow}>
        <ThemedText type="subtitle" style={styles.flex}>
          {patient.name || `환자 ${index + 1}`}
        </ThemedText>
        <SmallButton
          label="정보 수정"
          onPress={() => router.push({ pathname: '/patient/form', params: { id: patient.id } })}
        />
      </View>
      {stage ? <ThemedText themeColor="textSecondary">{stage}</ThemedText> : null}
      {patient.symptoms.length > 0 && (
        <ThemedText>주요 증상: {patient.symptoms.join(', ')}</ThemedText>
      )}
      {patient.interests.length > 0 && (
        <ThemedText>관심 분야: {patient.interests.join(', ')}</ThemedText>
      )}

      <View style={styles.recordList}>
        <ThemedText type="smallBold">복용 중인 약</ThemedText>
        {current_medications.map((m) => (
          <RecordRow
            key={m.id}
            title={[m.drug_name, m.dosage].filter(Boolean).join(' ')}
            meta={m.frequency}
            onPress={() => router.push({ pathname: '/medication/form', params: { ...params, id: m.id } })}
          />
        ))}
        {current_medications.length === 0 ? (
          <ThemedText type="small" themeColor="textSecondary">
            등록한 약이 없어요.
          </ThemedText>
        ) : null}
      </View>
      <View style={styles.recordList}>
        <ThemedText type="smallBold">진료 예약</ThemedText>
        {upcoming_visits.map((v) => (
          <RecordRow
            key={v.id}
            title={`${formatDate(v.visit_date)} (${dDay(v.visit_date)})`}
            meta={[v.hospital_name, v.department, v.visit_reason].filter(Boolean).join(' · ')}
            onPress={() => router.push({ pathname: '/visit/form', params: { ...params, id: v.id } })}
          />
        ))}
        {upcoming_visits.length === 0 ? (
          <ThemedText type="small" themeColor="textSecondary">
            잡힌 진료가 없어요.
          </ThemedText>
        ) : null}
      </View>
      <PendingVisits context={context} />
      <View style={styles.headerRow}>
        <View style={styles.flex}>
          <Button
            label="+ 약 추가"
            variant="secondary"
            onPress={() => router.push({ pathname: '/medication/form', params })}
          />
        </View>
        <View style={styles.flex}>
          <Button label="+ 진료 예약" variant="secondary" onPress={() => router.push({ pathname: '/visit/form', params })} />
        </View>
      </View>
    </Card>
  );
}

/** 이름(닉네임) 보기·수정. 홈 인사말 등 다른 화면은 다시 불러올 때 새 이름이 나온다 */
function NameCard({ name, onSaved }: { name: string; onSaved: () => void }) {
  const theme = useTheme();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(name);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const trimmed = draft.trim();

  const startEdit = () => {
    setDraft(name);
    setError(null);
    setEditing(true);
  };

  const save = async () => {
    if (saving) return;
    if (!trimmed) {
      setError('이름을 입력해 주세요.');
      return;
    }
    if (trimmed === name) {
      setEditing(false);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await updateUserName(currentUserId(), trimmed);
      setEditing(false);
      onSaved();
    } catch (e) {
      setError(toApiError(e).message);
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      // 맨 위 카드라 위쪽 먹색 선은 뺀다 (선이 많아 빽빽하다는 의견, 11/30 주현 님)
      <Card style={styles.firstCard}>
        <View style={styles.headerRow}>
          <ThemedText type="subtitle" style={styles.flex}>
            {name}님
          </ThemedText>
          {/* 이름 수정 API(PATCH /users/{user_id})가 없어 숨김 (constants/features.ts) */}
          {FEATURES.editName ? <Button label="이름 수정" variant="secondary" onPress={startEdit} /> : null}
        </View>
      </Card>
    );
  }

  return (
    <Card style={styles.firstCard}>
      <ThemedText type="smallBold">앱에서 부를 이름</ThemedText>
      <TextField
        value={draft}
        onChangeText={setDraft}
        placeholder="이름 또는 별명"
        accessibilityLabel="이름"
        maxLength={NAME_MAX_LENGTH}
        autoFocus
        returnKeyType="done"
        onSubmitEditing={save}
        editable={!saving}
      />
      {error ? (
        <ThemedText type="small" accessibilityRole="alert" style={{ color: theme.accent }}>
          {error}
        </ThemedText>
      ) : null}
      <View style={styles.headerRow}>
        <View style={styles.flex}>
          <Button label="취소" variant="secondary" onPress={() => setEditing(false)} disabled={saving} />
        </View>
        <View style={styles.flex}>
          <Button label={saving ? '저장하는 중…' : '저장'} onPress={save} disabled={saving || !trimmed} />
        </View>
      </View>
    </Card>
  );
}

export default function MyScreen() {
  const loadProfile = useCallback(() => getUserProfile(currentUserId()), []);
  const { data: profile, error, loading, reload } = useApi(loadProfile);
  // 돌보는 분 추가·수정 화면에서 돌아오면 다시 불러온다 (처음 열 때는 useApi가 이미 불러온다)
  const firstFocus = useRef(true);
  useFocusEffect(
    useCallback(() => {
      if (firstFocus.current) {
        firstFocus.current = false;
        return;
      }
      reload();
    }, [reload]),
  );
  const { scale: textScale, setScale: setTextScale } = useTextScale();
  const { session } = useAuth();
  const [loggingOut, setLoggingOut] = useState(false);
  const [savedDays, setSavedDays] = useState<number | null>(null);
  const [savingDays, setSavingDays] = useState<number | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const refreshDays = savedDays ?? profile?.feed_refresh_days ?? DEFAULT_REFRESH_DAYS;

  const saveRefreshDays = async (days: number) => {
    if (days === refreshDays || savingDays !== null) return;
    setSavingDays(days);
    setSaveError(null);
    try {
      const saved = await updateFeedSettings(currentUserId(), days);
      setSavedDays(saved.feed_refresh_days);
    } catch (e) {
      setSaveError(toApiError(e).message);
    } finally {
      setSavingDays(null);
    }
  };

  return (
    <Screen refreshing={loading && profile !== null} onRefresh={() => reload()}>
      {error ? <ErrorView message={error.message} onRetry={() => reload()} /> : null}
      {loading && profile === null ? <LoadingView /> : null}

      {profile ? (
        <>
          {/* 관계(며느리 등)는 화면에는 안 보여 주지만 AI 추천·챗봇 입력에는 그대로 쓰인다 */}
          <NameCard name={profile.name} onSaved={() => reload()} />

          <View style={styles.headerRow}>
            <ThemedText type="subtitle" style={styles.flex}>
              돌보는 분 ({profile.patients.length}명)
            </ThemedText>
            <Button
              label="+ 추가"
              variant="secondary"
              onPress={() => router.push({ pathname: '/patient/form' })}
            />
          </View>
          {profile.patients.map((context, index) => (
            <PatientCard key={context.patient.id} context={context} index={index} />
          ))}
          {profile.patients.length === 0 && (
            <ThemedText themeColor="textSecondary">아직 등록된 분이 없어요.</ThemedText>
          )}

          <Card>
            <ThemedText type="subtitle">새 연구 추천 주기</ThemedText>
            <ThemedText themeColor="textSecondary">
              맞춤 추천을 며칠마다 새로 만들지 골라 주세요. 바꾼 주기는 다음에 피드를 열 때부터 적용돼요.
            </ThemedText>
            <Select
              label="새 연구 추천 주기"
              value={savingDays ?? refreshDays}
              options={refreshDayOptions}
              onChange={saveRefreshDays}
              disabled={savingDays !== null}
            />
            {savingDays !== null ? (
              <ThemedText type="small" themeColor="textSecondary">
                저장하고 있어요…
              </ThemedText>
            ) : saveError ? (
              <ThemedText type="small" themeColor="textSecondary">
                저장하지 못했어요. {saveError}
              </ThemedText>
            ) : (
              <ThemedText type="small" themeColor="textSecondary">
                {refreshDays}일마다 새 추천을 만들어요.
              </ThemedText>
            )}
          </Card>
        </>
      ) : null}

      {/* 글자 크기는 서버와 상관없는 이 폰의 설정이라 프로필을 못 불러와도 보여 준다 */}
      <Card>
        <ThemedText type="subtitle">글자 크기</ThemedText>
        <View style={styles.wrapRow}>
          {TEXT_SCALES.map((s) => (
            <Chip key={s.key} label={s.label} selected={textScale === s.key} onPress={() => setTextScale(s.key)} />
          ))}
        </View>
        <ThemedText themeColor="textSecondary">이 크기로 연구 소식을 보여 드려요.</ThemedText>
      </Card>

      {/* 화면 모드도 이 폰에만 저장한다. 고르면 바로 바뀐다 */}
      <ThemeModeCard />

      {/* '어떤 설명이 편하세요? (쉽게/자세하게)'는 난이도별 요약을 만들지 정해질 때까지 숨긴다 (10/26) */}
      <Card>
        <ThemedText type="subtitle">도움이 필요하면</ThemedText>
        <ThemedText>치매상담콜센터 1899-9988 (24시간)</ThemedText>
        <ThemedText>가까운 치매안심센터에서 무료 검사를 받을 수 있어요</ThemedText>
      </Card>

      {/* 프로필을 못 불러와도(토큰 문제 등) 로그아웃은 할 수 있어야 해서 맨 아래 따로 둔다 */}
      <Card>
        <ThemedText type="subtitle">계정</ThemedText>
        {session ? <ThemedText themeColor="textSecondary">{session.user.email}</ThemedText> : null}
        <Button
          label={loggingOut ? '로그아웃하는 중…' : '로그아웃'}
          variant="secondary"
          disabled={loggingOut}
          onPress={() => {
            setLoggingOut(true);
            // 끝나면 세션이 지워져 로그인 화면으로 바뀐다 (이 화면은 닫힌다)
            logout();
          }}
        />
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  firstCard: {
    borderTopWidth: 0,
    paddingTop: 0,
  },
  smallButton: {
    minHeight: 36,
    justifyContent: 'center',
    paddingHorizontal: Spacing.three,
    borderRadius: Radius.card,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two,
  },
  flex: {
    flex: 1,
  },
  recordList: {
    gap: Spacing.one,
  },
  pendingRow: {
    gap: Spacing.one,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingTop: Spacing.two,
  },
  recordRow: {
    minHeight: MinTouch,
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingVertical: Spacing.one,
  },
  wrapRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: Spacing.two,
  },
  schemeButton: {
    flex: 1,
    minHeight: MinTouch * 2,
    alignItems: 'center',
    justifyContent: 'center',
    gap: Spacing.one,
  },
});
