/**
 * Capacitor-compatible platform runtime bridge for PWA & future native Android wrapper.
 * Abstracts storage, API server origin, and OS/Web notifications without coupling to window globals.
 */

const STORAGE_KEYS = {
  apiBaseUrl: 'jarvis_mobile_api_base_url',
  deviceToken: 'jarvis_mobile_device_token',
  deviceName: 'jarvis_mobile_device_name',
  deviceId: 'jarvis_mobile_device_id',
} as const;

export interface StoredMobileCredentials {
  deviceId: string | null;
  deviceName: string | null;
  deviceToken: string | null;
}

export function isCapacitorNative(): boolean {
  const win = typeof window !== 'undefined' ? (window as unknown as Record<string, unknown>) : null;
  const cap = win?.Capacitor as { isNativePlatform?: () => boolean } | undefined;
  return Boolean(cap?.isNativePlatform?.());
}

export function getStoredServerUrl(): string {
  try {
    return localStorage.getItem(STORAGE_KEYS.apiBaseUrl)?.trim().replace(/\/+$/, '') ?? '';
  } catch {
    return '';
  }
}

export function setStoredServerUrl(url: string): void {
  try {
    const cleaned = url.trim().replace(/\/+$/, '');
    if (cleaned) {
      localStorage.setItem(STORAGE_KEYS.apiBaseUrl, cleaned);
    } else {
      localStorage.removeItem(STORAGE_KEYS.apiBaseUrl);
    }
  } catch {
    // Ignore storage unavailability
  }
}

export function getStoredMobileCredentials(): StoredMobileCredentials {
  try {
    return {
      deviceId: localStorage.getItem(STORAGE_KEYS.deviceId),
      deviceName: localStorage.getItem(STORAGE_KEYS.deviceName),
      deviceToken: localStorage.getItem(STORAGE_KEYS.deviceToken),
    };
  } catch {
    return { deviceId: null, deviceName: null, deviceToken: null };
  }
}

export function setStoredMobileCredentials(creds: {
  deviceId: string;
  deviceName: string;
  deviceToken: string;
}): void {
  try {
    localStorage.setItem(STORAGE_KEYS.deviceId, creds.deviceId);
    localStorage.setItem(STORAGE_KEYS.deviceName, creds.deviceName);
    localStorage.setItem(STORAGE_KEYS.deviceToken, creds.deviceToken);
  } catch {
    // Ignore storage unavailability
  }
}

export function clearStoredMobileCredentials(): void {
  try {
    localStorage.removeItem(STORAGE_KEYS.deviceId);
    localStorage.removeItem(STORAGE_KEYS.deviceName);
    localStorage.removeItem(STORAGE_KEYS.deviceToken);
  } catch {
    // Ignore
  }
}

export function getNotificationSupportStatus(): NotificationPermission | 'unsupported' {
  if (typeof window === 'undefined' || !('Notification' in window)) {
    return 'unsupported';
  }
  return Notification.permission;
}

export async function requestMobileNotificationPermission(): Promise<NotificationPermission | 'unsupported'> {
  if (typeof window === 'undefined' || !('Notification' in window)) {
    return 'unsupported';
  }
  return Notification.requestPermission();
}

export async function dispatchLocalHudNotification(title: string, body: string): Promise<boolean> {
  if (typeof window === 'undefined' || !('Notification' in window)) {
    return false;
  }
  if (Notification.permission !== 'granted') {
    return false;
  }
  try {
    if ('serviceWorker' in navigator) {
      const reg = await navigator.serviceWorker.getRegistration();
      if (reg?.showNotification) {
        await reg.showNotification(title, {
          body,
          icon: '/icons/jarvis-icon.svg',
          badge: '/icons/jarvis-icon.svg',
          tag: 'jarvis-hud-alert',
        });
        return true;
      }
    }
    new Notification(title, { body, icon: '/icons/jarvis-icon.svg' });
    return true;
  } catch {
    return false;
  }
}

export function registerPwaServiceWorker(): void {
  if (typeof window === 'undefined' || isCapacitorNative()) {
    return;
  }
  if ('serviceWorker' in navigator && import.meta.env.PROD) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js').catch(() => undefined);
    });
  }
}
