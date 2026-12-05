import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet } from 'react-native';
import Ionicons from '@react-native-vector-icons/ionicons';

type Props = {
  onRetry: () => void;
  onBack?: () => void;
};

// Shown whenever the game server cannot be reached (the game needs internet).
export function ConnectionError({ onRetry, onBack }: Props) {
  return (
    <View style={styles.container} testID="connection-error">
      <Ionicons name="cloud-offline" size={64} color="#888" />
      <Text style={styles.title}>İnternet bağlantısı gerekli</Text>
      <Text style={styles.text}>
        Sunucuya ulaşılamadı. Bağlantınızı kontrol edip tekrar deneyin.
      </Text>
      <TouchableOpacity style={styles.retryButton} onPress={onRetry} activeOpacity={0.85} testID="connection-retry-button">
        <Ionicons name="refresh" size={20} color="#fff" />
        <Text style={styles.retryText}>Tekrar Dene</Text>
      </TouchableOpacity>
      {onBack && (
        <TouchableOpacity style={styles.backButton} onPress={onBack} activeOpacity={0.7} testID="connection-back-button">
          <Text style={styles.backText}>Geri Dön</Text>
        </TouchableOpacity>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 32,
    backgroundColor: '#1a1a2e',
  },
  title: {
    fontSize: 20,
    fontWeight: 'bold',
    color: '#fff',
    marginTop: 16,
    textAlign: 'center',
  },
  text: {
    fontSize: 14,
    color: '#aaa',
    marginTop: 8,
    marginBottom: 24,
    textAlign: 'center',
    lineHeight: 20,
  },
  retryButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    minHeight: 48,
    paddingHorizontal: 24,
    borderRadius: 12,
    backgroundColor: '#009688',
  },
  retryText: {
    fontSize: 16,
    fontWeight: '600',
    color: '#fff',
  },
  backButton: {
    minHeight: 48,
    paddingHorizontal: 24,
    justifyContent: 'center',
    marginTop: 8,
  },
  backText: {
    fontSize: 15,
    color: '#aaa',
  },
});
