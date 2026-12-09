import { useEffect, useState } from 'react';

export interface ClockSnapshot {
  timeText: string;
  secondsText: string;
  dateText: string;
  dayText: string;
  utcText: string;
}

function buildSnapshot(now: Date): ClockSnapshot {
  const hours = String(now.getHours()).padStart(2, '0');
  const minutes = String(now.getMinutes()).padStart(2, '0');
  const seconds = String(now.getSeconds()).padStart(2, '0');

  const dateText = now.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
  });
  const dayText = now.toLocaleDateString(undefined, { weekday: 'long' }).toUpperCase();
  const utcHours = String(now.getUTCHours()).padStart(2, '0');
  const utcMinutes = String(now.getUTCMinutes()).padStart(2, '0');

  return {
    timeText: `${hours}:${minutes}`,
    secondsText: seconds,
    dateText,
    dayText,
    utcText: `${utcHours}:${utcMinutes} UTC`,
  };
}

export function useClock(): ClockSnapshot {
  const [snapshot, setSnapshot] = useState<ClockSnapshot>(() => buildSnapshot(new Date()));

  useEffect(() => {
    const timer = window.setInterval(() => {
      setSnapshot(buildSnapshot(new Date()));
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  return snapshot;
}
