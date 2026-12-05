import React, { useEffect, useState } from 'react';
import {
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  Image,
  Dimensions,
  Linking,
} from 'react-native';
import { useRouter } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import Ionicons from '@react-native-vector-icons/ionicons';
import { BannerAd } from '../src/components/BannerAd';
import { getEpisodes, getPlayerStats } from '../src/services/api';
import { useAds } from '../src/context/AdContext';

const { width } = Dimensions.get('window');

const SPLAT_PROMO_IMAGE = 'https://customer-assets-wrfwihn1.emergentagent.net/job_c2c877cc-0160-494d-9472-eedbaa5a10a8/artifacts/c91ec1e3ec4f6a24_splat.jpg';
const SPLAT_PROMO_LINK = 'https://splat-paint-emergent.emergentapps.tr/api/go';

export default function MainMenu() {
  const router = useRouter();
  const { showInterstitial } = useAds();
  const [openEpisodeCount, setOpenEpisodeCount] = useState<number | null>(null);
  const [questionCount, setQuestionCount] = useState<number | null>(null);
  const [totalScore, setTotalScore] = useState<number>(0);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    try {
      const episodes = await getEpisodes();
      const openEpisodes = episodes.filter(ep => !ep.is_locked);
      setOpenEpisodeCount(openEpisodes.length);
      setQuestionCount(openEpisodes.reduce((sum, ep) => sum + ep.question_count, 0));

      const stats = await getPlayerStats();
      if (stats) {
        setTotalScore(stats.global_score);
      }
    } catch (error) {
      console.error('Error loading data:', error);
    }
  };

  const handleSettingsPress = async () => {
    await showInterstitial();
    router.push('/settings');
  };

  const handleMyScoresPress = async () => {
    await showInterstitial();
    router.push('/my-scores');
  };

  const handleLeaderboardPress = async () => {
    await showInterstitial();
    router.push('/leaderboard');
  };

  const handleEpisodeModePress = async () => {
    await showInterstitial();
    router.push('/episodes');
  };

  const handleMixedModePress = async () => {
    await showInterstitial();
    router.push('/quiz?mode=mixed');
  };

  const handlePromoPress = () => {
    Linking.openURL(SPLAT_PROMO_LINK);
  };

  return (
    <SafeAreaView style={styles.container}>
      <View style={styles.content}>
        {/* Banner Image */}
        <View style={styles.bannerContainer}>
          <Image
            source={require('../assets/images/banner.png')}
            style={styles.banner}
            resizeMode="cover"
          />
        </View>

        {/* Title */}
        <View style={styles.titleContainer}>
          <Text style={styles.title}>Taşacak Bu Deniz</Text>
        </View>

        {/* Game Mode Buttons - Primary Actions */}
        <View style={styles.gameModeContainer}>
          <TouchableOpacity
            style={styles.gameModeButton}
            onPress={handleEpisodeModePress}
            activeOpacity={0.85}
          >
            <View style={styles.gameModeIconContainer}>
              <Ionicons name="play-circle" size={32} color="#fff" />
            </View>
            <View style={styles.gameModeTextContainer}>
              <Text style={styles.gameModeTitle}>Bölüm Modu</Text>
              <Text style={styles.gameModeHint}>{openEpisodeCount ? `${openEpisodeCount} bölüm` : 'Yükleniyor...'} • Her biri 25 soru</Text>
            </View>
            <Ionicons name="chevron-forward" size={24} color="rgba(255,255,255,0.6)" />
          </TouchableOpacity>

          <TouchableOpacity
            style={[styles.gameModeButton, styles.mixedModeButton]}
            onPress={handleMixedModePress}
            activeOpacity={0.85}
          >
            <View style={[styles.gameModeIconContainer, styles.mixedIconContainer]}>
              <Ionicons name="shuffle" size={32} color="#fff" />
            </View>
            <View style={styles.gameModeTextContainer}>
              <Text style={styles.gameModeTitle}>Karışık Mod</Text>
              <Text style={styles.gameModeHint}>Sonsuz mod • {questionCount ? `${questionCount} soru` : 'Yükleniyor...'}</Text>
            </View>
            <Ionicons name="chevron-forward" size={24} color="rgba(255,255,255,0.6)" />
          </TouchableOpacity>
        </View>

        {/* Spacer */}
        <View style={styles.spacer} />

        {/* Utility Buttons - Secondary Actions */}
        <View style={styles.utilityContainer}>
          <TouchableOpacity
            style={styles.utilityButton}
            onPress={handleMyScoresPress}
            activeOpacity={0.7}
          >
            <Ionicons name="stats-chart" size={22} color="#ffc107" />
            <Text style={styles.utilityText}>Skorlarım</Text>
          </TouchableOpacity>

          <View style={styles.utilityDivider} />

          <TouchableOpacity
            style={styles.utilityButton}
            onPress={handleLeaderboardPress}
            activeOpacity={0.7}
            testID="menu-leaderboard-button"
          >
            <Ionicons name="trophy" size={22} color="#ffc107" />
            <Text style={styles.utilityText}>Liderlik</Text>
          </TouchableOpacity>

          <View style={styles.utilityDivider} />

          <TouchableOpacity
            style={styles.utilityButton}
            onPress={handleSettingsPress}
            activeOpacity={0.7}
          >
            <Ionicons name="settings" size={22} color="#888" />
            <Text style={styles.utilityText}>Ayarlar</Text>
          </TouchableOpacity>
        </View>

        {/* Splat & Paint promo */}
        <TouchableOpacity
          style={styles.promoCard}
          onPress={handlePromoPress}
          activeOpacity={0.85}
          testID="menu-splat-promo"
        >
          <Image source={{ uri: SPLAT_PROMO_IMAGE }} style={styles.promoImage} resizeMode="cover" />
        </TouchableOpacity>
      </View>

      {/* Banner Ad */}
      <BannerAd />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#1a1a2e',
  },
  content: {
    flex: 1,
    paddingHorizontal: 20,
  },
  bannerContainer: {
    height: 180,
    borderRadius: 16,
    overflow: 'hidden',
    marginTop: 16,
    marginBottom: 24,
    backgroundColor: '#2d2d44',
  },
  banner: {
    width: '100%',
    height: '100%',
  },
  titleOverlay: {
    position: 'absolute',
    bottom: 0,
    left: 0,
    right: 0,
    padding: 16,
    backgroundColor: 'rgba(0,0,0,0.7)',
  },
  titleContainer: {
    alignItems: 'center',
    marginBottom: 20,
  },
  title: {
    fontSize: 24,
    fontWeight: 'bold',
    color: '#fff',
  },
  subtitle: {
    fontSize: 14,
    color: '#009688',
    marginTop: 2,
  },
  gameModeContainer: {
    gap: 12,
  },
  gameModeButton: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#009688',
    borderRadius: 16,
    padding: 16,
    gap: 14,
    shadowColor: '#009688',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.3,
    shadowRadius: 8,
    elevation: 6,
  },
  mixedModeButton: {
    backgroundColor: '#e91e63',
    shadowColor: '#e91e63',
  },
  gameModeIconContainer: {
    width: 56,
    height: 56,
    borderRadius: 14,
    backgroundColor: 'rgba(255,255,255,0.2)',
    justifyContent: 'center',
    alignItems: 'center',
  },
  mixedIconContainer: {
    backgroundColor: 'rgba(255,255,255,0.2)',
  },
  gameModeTextContainer: {
    flex: 1,
  },
  gameModeTitle: {
    fontSize: 20,
    fontWeight: 'bold',
    color: '#fff',
  },
  gameModeHint: {
    fontSize: 13,
    color: 'rgba(255,255,255,0.8)',
    marginTop: 4,
  },
  spacer: {
    flex: 1,
  },
  utilityContainer: {
    flexDirection: 'row',
    backgroundColor: '#2d2d44',
    borderRadius: 12,
    marginBottom: 16,
    overflow: 'hidden',
  },
  utilityButton: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 14,
    gap: 6,
  },
  utilityDivider: {
    width: 1,
    backgroundColor: '#3d3d54',
  },
  utilityText: {
    fontSize: 14,
    fontWeight: '600',
    color: '#aaa',
  },
  promoCard: {
    borderRadius: 12,
    overflow: 'hidden',
    marginBottom: 12,
    backgroundColor: '#2d2d44',
  },
  promoImage: {
    width: '100%',
    aspectRatio: 2.5,
  },
});
