import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator, Alert, KeyboardAvoidingView, Platform, Pressable, SafeAreaView,
  ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import * as SecureStore from 'expo-secure-store';
import * as Location from 'expo-location';
import MapView, { Marker, Polyline, type MapPressEvent } from 'react-native-maps';
import { API_URL, request } from './src/api';
import type { Fare, Point, Profile, Ride, RideInput, Role, User } from './src/types';

const C = {
  navy: '#101C2E', ink: '#17233A', muted: '#7A8596', blue: '#275DFA',
  mint: '#B9FA69', bg: '#F3F6FA', white: '#FFFFFF', border: '#E7EBF2',
  danger: '#D84B51', softBlue: '#EBF0FF', darkMint: '#DBF9B5',
};
const KARACHI = { latitude: 24.8607, longitude: 67.0011, latitudeDelta: 0.075, longitudeDelta: 0.075 };
const TOKEN_KEY = 'raahi_session_v1';
type Tab = 'home' | 'trips' | 'account';
type PickMode = 'pickup' | 'dropoff';
const fmt = (value: number) => `Rs ${value.toLocaleString('en-PK')}`;
const point = (lat: number, lng: number): Point => ({ lat, lng });
const marker = (p: Point) => ({ latitude: p.lat, longitude: p.lng });
const message = (e: unknown) => e instanceof Error ? e.message : 'Something went wrong';

function ActionButton({ label, onPress, secondary = false, danger = false, disabled = false }: {
  label: string; onPress: () => void; secondary?: boolean; danger?: boolean; disabled?: boolean;
}) {
  return (
    <Pressable disabled={disabled} onPress={onPress}
      style={[styles.button, secondary && styles.buttonSecondary, danger && styles.buttonDanger, disabled && styles.disabled]}>
      <Text style={[styles.buttonText, secondary && styles.buttonSecondaryText]}>{label}</Text>
    </Pressable>
  );
}

function LabeledField({ title, value, onChangeText, placeholder, secureTextEntry = false, autoCapitalize = 'sentences' }: {
  title: string; value: string; onChangeText: (text: string) => void; placeholder: string;
  secureTextEntry?: boolean; autoCapitalize?: 'none' | 'sentences' | 'words' | 'characters';
}) {
  return (
    <View style={styles.field}>
      <Text style={styles.fieldTitle}>{title}</Text>
      <TextInput style={styles.input} value={value} onChangeText={onChangeText} placeholder={placeholder}
        placeholderTextColor="#9CA6B5" autoCapitalize={autoCapitalize} autoCorrect={false}
        secureTextEntry={secureTextEntry} accessibilityLabel={title} />
    </View>
  );
}

function Tag({ text, active = false }: { text: string; active?: boolean }) {
  return <View style={[styles.tag, active && styles.tagActive]}><Text style={[styles.tagText, active && styles.tagTextActive]}>{text}</Text></View>;
}

function Auth({ onAuthenticated }: { onAuthenticated: (session: { token: string; user: User }) => Promise<void> }) {
  const [mode, setMode] = useState<'register' | 'login'>('register');
  const [role, setRole] = useState<Role>('rider');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (busy) return;
    setBusy(true);
    try {
      if (mode === 'register' && name.trim().length < 2) throw new Error('Enter your full name.');
      if (password.length < 8) throw new Error('Password must contain at least 8 characters.');
      const session = await request<{ token: string; user: User }>(`/auth/${mode}`, 'POST', null,
        mode === 'register' ? { name: name.trim(), email: email.trim(), password, role }
          : { email: email.trim(), password });
      await onAuthenticated(session);
    } catch (error) { Alert.alert('Unable to continue', message(error)); }
    finally { setBusy(false); }
  };
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.authPage} keyboardShouldPersistTaps="handled">
        <View style={styles.brandSymbol}><Text style={styles.brandSymbolText}>R</Text></View>
        <Text style={styles.authEyebrow}>MOVE FREELY</Text>
        <Text style={styles.authTitle}>Your city.{"\n"}Your ride.</Text>
        <Text style={styles.authDesc}>One simple app for everyday journeys, whether you're riding or driving.</Text>
        <View style={styles.authCard}>
          <View style={styles.segment}>
            <Pressable style={[styles.segmentItem, mode === 'register' && styles.segmentSelected]} onPress={() => setMode('register')}>
              <Text style={[styles.segmentText, mode === 'register' && styles.segmentTextSelected]}>Create account</Text>
            </Pressable>
            <Pressable style={[styles.segmentItem, mode === 'login' && styles.segmentSelected]} onPress={() => setMode('login')}>
              <Text style={[styles.segmentText, mode === 'login' && styles.segmentTextSelected]}>Sign in</Text>
            </Pressable>
          </View>
          {mode === 'register' && <>
            <Text style={styles.fieldTitle}>I want to</Text>
            <View style={styles.roleRow}>
              <Pressable onPress={() => setRole('rider')} style={[styles.roleChoice, role === 'rider' && styles.roleSelected]}>
                <Text style={styles.roleEmoji}>↗</Text><Text style={styles.roleTitle}>Book rides</Text><Text style={styles.roleNote}>Rider</Text>
              </Pressable>
              <Pressable onPress={() => setRole('driver')} style={[styles.roleChoice, role === 'driver' && styles.roleSelected]}>
                <Text style={styles.roleEmoji}>◉</Text><Text style={styles.roleTitle}>Drive & earn</Text><Text style={styles.roleNote}>Driver</Text>
              </Pressable>
            </View>
            <LabeledField title="Full name" value={name} onChangeText={setName} placeholder="Your name" />
          </>}
          <LabeledField title="Email" value={email} onChangeText={setEmail} placeholder="you@example.com" autoCapitalize="none" />
          <LabeledField title="Password" value={password} onChangeText={setPassword} placeholder="At least 8 characters" secureTextEntry autoCapitalize="none" />
          <ActionButton disabled={busy} label={busy ? 'Please wait…' : mode === 'register' ? 'Get started  →' : 'Sign in  →'} onPress={submit} />
        </View>
        <Text style={styles.disclaimer}>Early-access MVP · Cash fares · Available wherever the server is running</Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

function RideCard({ ride, currentRole, onAction, busy }: {
  ride: Ride; currentRole: Role; onAction?: (action: string, ride: Ride) => void; busy?: boolean;
}) {
  const action = currentRole === 'driver' && ride.status === 'requested' ? ['accept', 'Accept request']
    : currentRole === 'driver' && ride.status === 'accepted' ? ['start', 'Start trip']
      : currentRole === 'driver' && ride.status === 'started' ? ['complete', 'Complete trip'] : null;
  return (
    <View style={styles.rideCard}>
      <View style={styles.rideHeader}><Tag text={ride.status.toUpperCase()} active={ride.status === 'started'} /><Text style={styles.fare}>{fmt(ride.fare_pkr)}</Text></View>
      <View style={styles.routeItem}><View style={styles.dotBlue} /><View style={{ flex: 1 }}><Text style={styles.routeCaption}>PICKUP</Text><Text style={styles.routeText}>{ride.pickup_address}</Text></View></View>
      <View style={styles.routeConnector} />
      <View style={styles.routeItem}><View style={styles.dotDark} /><View style={{ flex: 1 }}><Text style={styles.routeCaption}>DESTINATION</Text><Text style={styles.routeText}>{ride.drop_address}</Text></View></View>
      <View style={styles.rideMeta}><Text style={styles.metaText}>{ride.distance_km.toFixed(1)} km estimated</Text><Text style={styles.metaText}>Cash payment</Text></View>
      {ride.driver_name && currentRole === 'rider' && <Text style={styles.assigned}>Driver: {ride.driver_name} · {ride.vehicle} · {ride.plate}</Text>}
      {currentRole === 'driver' && ride.rider_name && <Text style={styles.assigned}>Passenger: {ride.rider_name}</Text>}
      {action && onAction && <ActionButton disabled={busy} label={action[1]} onPress={() => onAction(action[0], ride)} />}
      {onAction && ['requested', 'accepted'].includes(ride.status) &&
        (currentRole === 'rider' || currentRole === 'driver' && ride.driver_id) &&
        <Pressable disabled={busy} onPress={() => onAction('cancel', ride)} style={styles.cancelLink}><Text style={styles.cancelText}>Cancel trip</Text></Pressable>}
    </View>
  );
}

function MapPanel({ pickup, dropoff, driver, onTap, picking, interactive = true, driverLabel = 'Assigned driver' }: {
  pickup: Point | null; dropoff: Point | null; driver?: Point | null;
  onTap?: (event: MapPressEvent) => void; picking?: PickMode; interactive?: boolean; driverLabel?: string;
}) {
  const map = useRef<MapView>(null);
  useEffect(() => {
    const coords = [pickup, dropoff, driver].filter((p): p is Point => !!p).map(marker);
    if (coords.length > 1) {
      map.current?.fitToCoordinates(coords, { edgePadding: { top: 45, bottom: 45, left: 45, right: 45 }, animated: true });
    } else if (coords.length === 1) {
      map.current?.animateToRegion({ ...coords[0], latitudeDelta: 0.045, longitudeDelta: 0.045 }, 400);
    }
  }, [pickup?.lat, pickup?.lng, dropoff?.lat, dropoff?.lng, driver?.lat, driver?.lng]);
  return (
    <View style={styles.mapBox}>
      <MapView ref={map} style={StyleSheet.absoluteFill} initialRegion={KARACHI} onPress={interactive ? onTap : undefined}
        showsCompass showsScale={false}>
        {pickup && <Marker coordinate={marker(pickup)} title="Pickup" pinColor={C.blue} />}
        {dropoff && <Marker coordinate={marker(dropoff)} title="Destination" pinColor={C.navy} />}
        {pickup && dropoff && <Polyline coordinates={[marker(pickup), marker(dropoff)]} strokeColor={C.blue} strokeWidth={4} lineDashPattern={[7, 6]} />}
        {driver && <Marker coordinate={marker(driver)} title={driverLabel} pinColor="#46A76A" />}
      </MapView>
      <View style={styles.mapHint}><Text style={styles.mapHintText}>{interactive ? `Tap map to set ${picking === 'pickup' ? 'pickup' : 'destination'}` : 'Trip overview · Not turn-by-turn navigation'}</Text></View>
    </View>
  );
}

export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [booting, setBooting] = useState(true);
  const [tab, setTab] = useState<Tab>('home');
  const [active, setActive] = useState<Ride | null>(null);
  const [available, setAvailable] = useState<Ride[]>([]);
  const [history, setHistory] = useState<Ride[]>([]);
  const [fare, setFare] = useState<Fare | null>(null);
  const [pickup, setPickup] = useState<Point | null>(null);
  const [dropoff, setDropoff] = useState<Point | null>(null);
  const [pickupAddress, setPickupAddress] = useState('');
  const [dropAddress, setDropAddress] = useState('');
  const [picking, setPicking] = useState<PickMode>('dropoff');
  const [vehicle, setVehicle] = useState('');
  const [plate, setPlate] = useState('');
  const [selected, setSelected] = useState<Ride | null>(null);
  const [busy, setBusy] = useState(false);
  const bookingKey = useRef<string | null>(null);
  useEffect(() => { bookingKey.current = null; }, [
    pickup?.lat, pickup?.lng, dropoff?.lat, dropoff?.lng, pickupAddress, dropAddress,
  ]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const saved = await SecureStore.getItemAsync(TOKEN_KEY);
        if (!saved) return;
        const me = await request<Profile>('/me', 'GET', saved);
        if (!cancelled) { setToken(saved); setProfile(me); setVehicle(me.driver?.vehicle || ''); setPlate(me.driver?.plate || ''); }
      } catch {
        await SecureStore.deleteItemAsync(TOKEN_KEY).catch(() => undefined);
      } finally { if (!cancelled) setBooting(false); }
    })();
    return () => { cancelled = true; };
  }, []);

  const refresh = useCallback(async (authToken: string, role: Role) => {
    const getActive = request<Ride | null>('/rides/active', 'GET', authToken);
    const getOther = role === 'driver'
      ? request<Ride[]>('/rides/available', 'GET', authToken)
      : Promise.resolve([] as Ride[]);
    const [trip, open] = await Promise.all([getActive, getOther]);
    setActive(trip);
    setAvailable(open);
  }, []);

  useEffect(() => {
    if (!token || !profile) return;
    let alive = true;
    // A small, predictable polling interval works without a persistent socket for MVP.
    const update = () => { if (alive) refresh(token, profile.role).catch(() => undefined); };
    update();
    const interval = setInterval(update, 4000);
    return () => { alive = false; clearInterval(interval); };
  }, [token, profile?.role, refresh]);

  useEffect(() => {
    if (!token || tab !== 'trips') return;
    request<Ride[]>('/rides/history', 'GET', token).then(setHistory).catch(e => Alert.alert('History', message(e)));
  }, [token, tab, active?.id]);

  useEffect(() => {
    if (!token || !profile || profile.role !== 'rider' || !pickup || !dropoff || active) { setFare(null); return; }
    let cancelled = false;
    const route = { pickup, dropoff, pickup_address: pickupAddress || 'Pinned pickup', drop_address: dropAddress || 'Pinned destination' };
    request<Fare>('/rides/quote', 'POST', token, route).then(value => { if (!cancelled) setFare(value); })
      .catch(() => { if (!cancelled) setFare(null); });
    return () => { cancelled = true; };
  }, [token, profile?.role, pickup?.lat, pickup?.lng, dropoff?.lat, dropoff?.lng, active?.id]);

  useEffect(() => {
    if (!token || !profile) return;
    if (profile.role === 'driver' && !profile.driver?.online && !active) return;
    let mounted = true;
    let subscription: Location.LocationSubscription | undefined;
    let heartbeat: ReturnType<typeof setInterval> | undefined;
    let heartbeatBusy = false;
    (async () => {
      try {
        const permission = await Location.requestForegroundPermissionsAsync();
        if (!mounted || permission.status !== 'granted') return;
        const location = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
        if (!mounted) return;
        const current = point(location.coords.latitude, location.coords.longitude);
        if (profile.role === 'rider') {
          setPickup(existing => existing || current);
          setPickupAddress(text => text || 'My current location');
        } else {
          const initial = await request<NonNullable<Profile['driver']>>('/drivers/me', 'PATCH', token, { location: current });
          if (mounted) setProfile(old => old ? { ...old, driver: initial } : old);
          // Refresh genuine device GPS while stationary; no client-only keepalive.
          heartbeat = setInterval(async () => {
            if (!mounted || heartbeatBusy) return;
            heartbeatBusy = true;
            try {
              const fix = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
              if (mounted) {
                const updated = await request<NonNullable<Profile['driver']>>('/drivers/me', 'PATCH', token,
                  { location: point(fix.coords.latitude, fix.coords.longitude) });
                if (mounted) setProfile(old => old ? { ...old, driver: updated } : old);
              }
            } catch { /* A failed GPS refresh intentionally lets server presence expire. */ }
            finally { heartbeatBusy = false; }
          }, 25000);
          subscription = await Location.watchPositionAsync({ accuracy: Location.Accuracy.Balanced, distanceInterval: 40, timeInterval: 15000 },
            update => {
              if (!mounted) return;
              request<NonNullable<Profile['driver']>>('/drivers/me', 'PATCH', token,
                { location: point(update.coords.latitude, update.coords.longitude) })
                .then(latest => { if (mounted) setProfile(old => old ? { ...old, driver: latest } : old); })
                .catch(() => undefined);
            });
        }
      } catch { /* GPS may be unavailable; map pin selection remains usable. */ }
    })();
    return () => { mounted = false; subscription?.remove(); if (heartbeat) clearInterval(heartbeat); };
  }, [token, profile?.role, profile?.driver?.online, active?.id]);

  const onAuthenticated = async (session: { token: string; user: User }) => {
    await SecureStore.setItemAsync(TOKEN_KEY, session.token);
    setToken(session.token);
    setProfile({ ...session.user, driver: session.user.role === 'driver'
      ? { online: 0, vehicle: '', plate: '', lat: null, lng: null, last_seen: null,
        verification_status: 'pending', vehicle_verification_status: 'pending' } : null });
    setTab('home');
  };
  const logout = async () => {
    if (token) await request('/auth/logout', 'POST', token).catch(() => undefined);
    await SecureStore.deleteItemAsync(TOKEN_KEY);
    setToken(null); setProfile(null); setActive(null); setAvailable([]); setHistory([]);
    setPickup(null); setDropoff(null); setPickupAddress(''); setDropAddress(''); setFare(null);
  };

  const perform = async (action: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    try { await action(); } catch (e) { Alert.alert('Unable to continue', message(e)); }
    finally { setBusy(false); }
  };

  const actOnRide = (action: string, ride: Ride) => {
    if (action === 'cancel') {
      Alert.alert('Cancel this ride?', 'The other person will be notified when the app refreshes.', [
        { text: 'Keep ride', style: 'cancel' },
        { text: 'Cancel ride', style: 'destructive', onPress: () => perform(async () => {
          await request(`/rides/${ride.id}/cancel`, 'POST', token);
          if (token && profile) await refresh(token, profile.role);
        }) },
      ]);
      return;
    }
    perform(async () => {
      const changed = await request<Ride>(`/rides/${ride.id}/${action}`, 'POST', token);
      setSelected(null);
      setActive(['completed', 'cancelled'].includes(changed.status) ? null : changed);
      if (token && profile) await refresh(token, profile.role);
    });
  };

  const onMapTap = (event: MapPressEvent) => {
    const { latitude, longitude } = event.nativeEvent.coordinate;
    if (picking === 'pickup') {
      setPickup(point(latitude, longitude));
      setPickupAddress(`${latitude.toFixed(5)}, ${longitude.toFixed(5)}`);
      setPicking('dropoff');
    } else {
      setDropoff(point(latitude, longitude));
      setDropAddress(`${latitude.toFixed(5)}, ${longitude.toFixed(5)}`);
    }
  };
  const book = () => perform(async () => {
    if (!token || !pickup || !dropoff) throw new Error('Tap the map to choose pickup and destination.');
    if (!pickupAddress.trim() || !dropAddress.trim()) throw new Error('Enter pickup and destination labels.');
    if (!bookingKey.current) {
      bookingKey.current = `ride-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
    }
    const payload: RideInput = {
      pickup, dropoff, pickup_address: pickupAddress.trim(), drop_address: dropAddress.trim(),
      request_key: bookingKey.current,
    };
    const ride = await request<Ride>('/rides', 'POST', token, payload);
    bookingKey.current = null;
    setActive(ride);
    setDropoff(null); setDropAddress(''); setFare(null);
  });

  const updateDriver = (body: { online?: boolean; vehicle?: string; plate?: string }) => perform(async () => {
    if (!token) return;
    let payload: unknown = body;
    if (body.online === true) {
      const allowed = await Location.requestForegroundPermissionsAsync();
      if (allowed.status !== 'granted') throw new Error('Location permission is required to go online.');
      const gps = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      payload = { ...body, location: point(gps.coords.latitude, gps.coords.longitude) };
    }
    const driver = await request<NonNullable<Profile['driver']>>('/drivers/me', 'PATCH', token, payload);
    setProfile(old => old ? { ...old, driver } : old);
    await refresh(token, 'driver');
  });

  if (booting) return <View style={styles.loading}><ActivityIndicator size="large" color={C.blue} /><Text>Loading RaaHi…</Text></View>;
  if (!token || !profile) return <SafeAreaView style={styles.root}><StatusBar style="dark" /><Auth onAuthenticated={onAuthenticated} /></SafeAreaView>;

  const isRider = profile.role === 'rider';
  const online = Boolean(profile.driver?.online);
  const visibleRide = active || selected;
  const mapPickup = visibleRide ? point(visibleRide.pickup_lat, visibleRide.pickup_lng) : isRider ? pickup : null;
  const mapDropoff = visibleRide ? point(visibleRide.drop_lat, visibleRide.drop_lng) : isRider ? dropoff : null;
  const driverMarker = isRider
    ? active?.driver_lat != null && active.driver_lng != null
      ? point(active.driver_lat, active.driver_lng) : null
    : profile.driver?.lat != null && profile.driver.lng != null
      ? point(profile.driver.lat, profile.driver.lng) : null;

  return (
    <SafeAreaView style={styles.root}>
      <StatusBar style="light" backgroundColor={C.navy} />
      <View style={styles.header}>
        <View><Text style={styles.brandCaption}>RAAHI  /  {isRider ? 'RIDER' : 'DRIVER'}</Text>
          <Text style={styles.greeting}>Hi, {profile.name.split(' ')[0]} <Text style={{ color: C.mint }}>↗</Text></Text></View>
        <Pressable onPress={() => setTab('account')} accessibilityLabel="Account"><View style={styles.avatar}><Text style={styles.avatarText}>{profile.name.slice(0, 1).toUpperCase()}</Text></View></Pressable>
      </View>
      {tab === 'home' && <>
        <MapPanel pickup={mapPickup} dropoff={mapDropoff} driver={driverMarker} driverLabel={isRider ? 'Assigned driver' : 'Your last location'} onTap={onMapTap} picking={picking} interactive={isRider && !active} />
        {isRider ? <ScrollView style={styles.content} contentContainerStyle={styles.contentInner} keyboardShouldPersistTaps="handled">
          {active ? <>
            <Text style={styles.sectionEyebrow}>YOUR CURRENT TRIP</Text>
            <Text style={styles.sectionHeading}>{active.status === 'requested' ? 'Finding your driver…' : active.status === 'accepted' ? 'Driver on the way' : 'Your trip is underway'}</Text>
            <RideCard ride={active} currentRole="rider" onAction={actOnRide} busy={busy} />
            <Text style={styles.helper}>Status refreshes every 4 seconds. The line on the map is approximate.</Text>
          </> : <>
            <Text style={styles.sectionEyebrow}>LET'S GET MOVING</Text>
            <Text style={styles.sectionHeading}>Where to today?</Text>
            <View style={styles.pickChoices}>
              <Pressable onPress={() => setPicking('pickup')} style={[styles.pickChoice, picking === 'pickup' && styles.pickChoiceSelected]}>
                <Text style={[styles.pickChoiceText, picking === 'pickup' && styles.pickChoiceSelectedText]}>◉ Pickup pin</Text>
              </Pressable>
              <Pressable onPress={() => setPicking('dropoff')} style={[styles.pickChoice, picking === 'dropoff' && styles.pickChoiceSelected]}>
                <Text style={[styles.pickChoiceText, picking === 'dropoff' && styles.pickChoiceSelectedText]}>◆ Destination pin</Text>
              </Pressable>
            </View>
            <LabeledField title="Pickup name" value={pickupAddress} onChangeText={setPickupAddress} placeholder="Select on the map" />
            <LabeledField title="Destination name" value={dropAddress} onChangeText={setDropAddress} placeholder="Tap map to choose destination" />
            <View style={styles.estimateRow}>
              <View><Text style={styles.routeCaption}>ESTIMATED CASH FARE</Text><Text style={styles.estimatePrice}>{fare ? fmt(fare.fare_pkr) : '—'}</Text></View>
              <Text style={styles.estimateKm}>{fare ? `${fare.distance_km.toFixed(1)} km` : 'Choose both pins'}</Text>
            </View>
            <ActionButton label={busy ? 'Requesting…' : 'Request a ride  →'} disabled={busy || !fare || !pickup || !dropoff} onPress={book} />
            <Text style={styles.helper}>Estimates use straight-line distance with a fixed road factor. Final road distance may differ.</Text>
          </>}
        </ScrollView> : <ScrollView style={styles.content} contentContainerStyle={styles.contentInner}>
          <View style={styles.driverOnlineRow}>
            <View><Text style={styles.sectionEyebrow}>DRIVER DASHBOARD</Text><Text style={styles.sectionHeading}>{online ? 'You are online' : 'You are offline'}</Text></View>
            <Pressable onPress={() => updateDriver({ online: !online })} disabled={busy} style={[styles.onlineToggle, online && styles.onlineToggleActive]}>
              <Text style={[styles.onlineToggleText, online && { color: C.navy }]}>{online ? 'GO OFFLINE' : 'GO ONLINE'}</Text>
            </Pressable>
          </View>
          {profile.driver?.verification_status !== 'verified' || profile.driver?.vehicle_verification_status !== 'verified'
            ? <View style={styles.notice}><Text style={styles.noticeText}>Driver or vehicle approval is pending or suspended. A staff review is required before you can go online.</Text></View> : null}
          {active ? <><Text style={styles.sectionEyebrow}>CURRENT PASSENGER</Text><RideCard ride={active} currentRole="driver" onAction={actOnRide} busy={busy} /></> : <>
            <Text style={styles.sectionEyebrow}>OPEN REQUESTS</Text>
            <Text style={styles.subheading}>{online ? `${available.length} open rides in the service area` : 'Go online to see ride requests'}</Text>
            {online && available.length === 0 ? <View style={styles.empty}><Text style={styles.emptyTitle}>No requests just yet</Text><Text style={styles.helper}>New trips appear here automatically.</Text></View> : null}
            {online && available.map(ride => <View key={ride.id}>
              <RideCard ride={ride} currentRole="driver" onAction={actOnRide} busy={busy} />
              <Pressable onPress={() => setSelected(ride)} style={styles.previewLink}><Text style={styles.previewLinkText}>Preview route on map ↑</Text></Pressable>
            </View>)}
          </>}
        </ScrollView>}
      </>}
      {tab === 'trips' && <ScrollView style={styles.fullPage} contentContainerStyle={styles.contentInner}>
        <Text style={styles.sectionEyebrow}>YOUR JOURNEYS</Text><Text style={styles.sectionHeading}>Trip history</Text>
        {history.length === 0 && <View style={styles.empty}><Text style={styles.emptyTitle}>No completed journeys</Text><Text style={styles.helper}>Your completed and cancelled rides will appear here.</Text></View>}
        {history.map(ride => <RideCard key={ride.id} ride={ride} currentRole={profile.role} />)}
      </ScrollView>}
      {tab === 'account' && <ScrollView style={styles.fullPage} contentContainerStyle={styles.contentInner}>
        <Text style={styles.sectionEyebrow}>YOUR DETAILS</Text><Text style={styles.sectionHeading}>Account</Text>
        <View style={styles.accountCard}><Text style={styles.accountName}>{profile.name}</Text><Text style={styles.accountEmail}>{profile.email}</Text><Tag text={profile.role.toUpperCase()} /></View>
        {!isRider && <View style={styles.accountCard}>
          <Text style={styles.accountName}>Your vehicle</Text>
          <Text style={styles.helper}>Driver: {profile.driver?.verification_status || 'pending'} · Vehicle: {profile.driver?.vehicle_verification_status || 'pending'}</Text>
          <Text style={styles.helper}>Saving a changed vehicle or plate resets approval and takes you offline. A staff review is required.</Text>
          <LabeledField title="Vehicle" value={vehicle} onChangeText={setVehicle} placeholder="e.g. Suzuki Alto" />
          <LabeledField title="License plate" value={plate} onChangeText={setPlate} placeholder="e.g. ABC-123" autoCapitalize="characters" />
          <ActionButton label="Save vehicle" disabled={busy} onPress={() => updateDriver({ vehicle, plate })} />
        </View>}
        <View style={styles.accountCard}><Text style={styles.routeCaption}>API SERVER</Text><Text style={styles.serverText}>{API_URL}</Text>
          <Text style={styles.helper}>Cash-only MVP. Do not use for real passenger transport without verification, safety, payments and production deployment.</Text></View>
        <ActionButton label="Sign out" secondary onPress={() => perform(logout)} />
      </ScrollView>}
      <View style={styles.nav}>
        {([['home', '⌂', 'Home'], ['trips', '▤', 'Trips'], ['account', '◉', 'Account']] as const).map(([key, icon, title]) =>
          <Pressable key={key} onPress={() => setTab(key)} style={styles.navItem} accessibilityRole="tab" accessibilityState={{ selected: tab === key }}>
            <Text style={[styles.navIcon, tab === key && styles.navActive]}>{icon}</Text>
            <Text style={[styles.navLabel, tab === key && styles.navActive]}>{title}</Text>
          </Pressable>)}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: C.bg, paddingTop: Platform.OS === 'android' ? 25 : 0 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12 },
  header: { backgroundColor: C.navy, paddingHorizontal: 24, paddingVertical: 18, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brandCaption: { color: C.mint, fontWeight: '900', fontSize: 10, letterSpacing: 3, marginBottom: 6 },
  greeting: { color: C.white, fontSize: 28, fontWeight: '900', letterSpacing: -0.8 },
  avatar: { backgroundColor: '#34425A', width: 43, height: 43, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: C.white, fontSize: 18, fontWeight: '800' },
  mapBox: { height: '39%', overflow: 'hidden', backgroundColor: '#D9E4EF' },
  mapHint: { position: 'absolute', bottom: 12, alignSelf: 'center', backgroundColor: C.white, paddingHorizontal: 14, paddingVertical: 9, borderRadius: 25, elevation: 3 },
  mapHintText: { color: C.ink, fontSize: 11, fontWeight: '800' },
  content: { flex: 1, backgroundColor: C.bg },
  contentInner: { padding: 22, paddingBottom: 38 },
  fullPage: { flex: 1 },
  sectionEyebrow: { color: C.blue, fontSize: 11, letterSpacing: 2.2, fontWeight: '900', marginBottom: 4 },
  sectionHeading: { color: C.navy, fontSize: 25, fontWeight: '900', letterSpacing: -0.6, marginBottom: 18 },
  subheading: { color: C.muted, fontSize: 13, marginBottom: 18, lineHeight: 20 },
  pickChoices: { flexDirection: 'row', gap: 8, marginBottom: 14 },
  pickChoice: { flex: 1, borderRadius: 12, backgroundColor: C.white, borderWidth: 1, borderColor: C.border, paddingVertical: 12, alignItems: 'center' },
  pickChoiceSelected: { backgroundColor: C.softBlue, borderColor: C.blue },
  pickChoiceText: { fontSize: 12, fontWeight: '800', color: C.muted },
  pickChoiceSelectedText: { color: C.blue },
  field: { marginBottom: 14 }, fieldTitle: { fontSize: 11, color: C.muted, fontWeight: '800', letterSpacing: 0.7, marginBottom: 7 },
  input: { backgroundColor: C.white, paddingHorizontal: 15, paddingVertical: 13, color: C.ink, borderWidth: 1, borderColor: C.border, borderRadius: 12, fontSize: 14 },
  estimateRow: { backgroundColor: C.white, borderRadius: 15, borderColor: C.border, borderWidth: 1, marginBottom: 12, padding: 16, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  estimatePrice: { color: C.navy, fontWeight: '900', fontSize: 26, marginTop: 6 },
  estimateKm: { color: C.muted, fontWeight: '800', fontSize: 12 },
  button: { backgroundColor: C.blue, padding: 16, borderRadius: 14, alignItems: 'center', marginTop: 6 },
  buttonText: { color: C.white, fontWeight: '900', fontSize: 14 },
  buttonSecondary: { backgroundColor: C.white, borderWidth: 1, borderColor: C.border },
  buttonSecondaryText: { color: C.navy },
  buttonDanger: { backgroundColor: C.danger }, disabled: { opacity: 0.48 },
  helper: { color: C.muted, fontSize: 11, lineHeight: 17, marginTop: 12 },
  rideCard: { backgroundColor: C.white, borderRadius: 18, padding: 17, borderWidth: 1, borderColor: C.border, marginBottom: 14 },
  rideHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18 },
  tag: { backgroundColor: '#EDF1F5', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 20, alignSelf: 'flex-start' },
  tagActive: { backgroundColor: C.darkMint }, tagText: { color: '#697789', fontWeight: '900', fontSize: 10, letterSpacing: 1 },
  tagTextActive: { color: C.navy }, fare: { fontSize: 22, color: C.navy, fontWeight: '900' },
  routeItem: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  dotBlue: { width: 13, height: 13, borderRadius: 7, backgroundColor: C.blue },
  dotDark: { width: 13, height: 13, borderRadius: 3, backgroundColor: C.navy },
  routeConnector: { width: 2, height: 20, backgroundColor: C.border, marginLeft: 5.5, marginVertical: 4 },
  routeCaption: { color: C.muted, fontSize: 10, letterSpacing: 1, fontWeight: '900' },
  routeText: { color: C.ink, fontWeight: '800', fontSize: 13, marginTop: 4 },
  rideMeta: { flexDirection: 'row', justifyContent: 'space-between', borderTopWidth: 1, borderColor: C.border, marginTop: 17, paddingTop: 14 },
  metaText: { color: C.muted, fontSize: 11, fontWeight: '700' },
  assigned: { color: C.navy, fontWeight: '700', fontSize: 12, marginVertical: 14 },
  cancelLink: { paddingTop: 16, alignItems: 'center' }, cancelText: { color: C.danger, fontWeight: '800', fontSize: 12 },
  nav: { flexDirection: 'row', backgroundColor: C.white, borderTopWidth: 1, borderTopColor: C.border, paddingBottom: 5 },
  navItem: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 10 },
  navIcon: { color: C.muted, fontSize: 23, lineHeight: 26 }, navLabel: { color: C.muted, fontSize: 10, fontWeight: '800', marginTop: 3 },
  navActive: { color: C.blue },
  driverOnlineRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  onlineToggle: { backgroundColor: C.navy, paddingVertical: 12, paddingHorizontal: 11, borderRadius: 12 },
  onlineToggleActive: { backgroundColor: C.mint }, onlineToggleText: { color: C.white, fontWeight: '900', fontSize: 10 },
  notice: { padding: 16, backgroundColor: '#FFF0CD', borderRadius: 12, marginBottom: 16 }, noticeText: { color: '#7A5724', fontSize: 12, lineHeight: 18 },
  empty: { backgroundColor: C.white, borderRadius: 17, padding: 25, alignItems: 'center', marginTop: 12 },
  emptyTitle: { color: C.navy, fontSize: 18, fontWeight: '900' },
  previewLink: { paddingBottom: 17, alignItems: 'center' }, previewLinkText: { color: C.blue, fontWeight: '800', fontSize: 12 },
  accountCard: { backgroundColor: C.white, borderRadius: 16, borderWidth: 1, borderColor: C.border, padding: 20, marginBottom: 18 },
  accountName: { color: C.navy, fontWeight: '900', fontSize: 19, marginBottom: 5 },
  accountEmail: { color: C.muted, fontSize: 13, marginBottom: 12 },
  serverText: { color: C.ink, fontSize: 13, fontWeight: '700', marginTop: 6 },
  authPage: { padding: 25, paddingTop: 55, paddingBottom: 45, backgroundColor: C.bg, flexGrow: 1 },
  brandSymbol: { width: 54, height: 54, borderRadius: 20, backgroundColor: C.blue, justifyContent: 'center', alignItems: 'center', marginBottom: 22 },
  brandSymbolText: { color: C.white, fontWeight: '900', fontSize: 28 },
  authEyebrow: { color: C.blue, letterSpacing: 3, fontWeight: '900', fontSize: 11, marginBottom: 6 },
  authTitle: { color: C.navy, fontSize: 40, fontWeight: '900', letterSpacing: -2, lineHeight: 45 },
  authDesc: { color: C.muted, lineHeight: 21, marginVertical: 15, maxWidth: 310 },
  authCard: { backgroundColor: C.white, padding: 17, borderRadius: 20, borderWidth: 1, borderColor: C.border, marginTop: 9 },
  segment: { flexDirection: 'row', backgroundColor: C.bg, borderRadius: 12, padding: 4, marginBottom: 20 },
  segmentItem: { flex: 1, paddingVertical: 12, alignItems: 'center', borderRadius: 9 },
  segmentSelected: { backgroundColor: C.navy }, segmentText: { fontSize: 12, color: C.muted, fontWeight: '800' },
  segmentTextSelected: { color: C.white },
  roleRow: { flexDirection: 'row', gap: 10, marginBottom: 18 },
  roleChoice: { flex: 1, padding: 14, backgroundColor: C.bg, borderWidth: 1, borderColor: C.border, borderRadius: 13 },
  roleSelected: { backgroundColor: C.softBlue, borderColor: C.blue },
  roleEmoji: { fontSize: 24, color: C.blue, marginBottom: 8 }, roleTitle: { color: C.navy, fontWeight: '900', fontSize: 13 },
  roleNote: { color: C.muted, fontSize: 11, marginTop: 3 },
  disclaimer: { color: C.muted, fontSize: 11, lineHeight: 17, textAlign: 'center', marginTop: 20 },
});
