'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Play, Pause, Mic, Download, FileText, Loader2 } from 'lucide-react';

const WAVEFORM_BARS = [
  0.32, 0.55, 0.78, 0.44, 0.92, 0.65, 0.38, 0.72, 0.85, 0.48, 0.61, 0.95, 0.52, 0.36,
  0.74, 0.88, 0.45, 0.69, 0.82, 0.39, 0.58, 0.91, 0.47, 0.64, 0.76, 0.42, 0.53, 0.35,
];

function formatDuration(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '0:00';
  const total = Math.floor(sec);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

export function useAuthenticatedMediaUrl(src?: string | null): { resolvedUrl: string | null; loading: boolean } {
  const [resolvedUrl, setResolvedUrl] = useState<string | null>(() => {
    if (!src) return null;
    if (src.startsWith('blob:') || src.startsWith('data:')) return src;
    return null;
  });
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!src) {
      setResolvedUrl(null);
      return;
    }
    if (src.startsWith('blob:') || src.startsWith('data:')) {
      setResolvedUrl(src);
      return;
    }

    let cancelled = false;
    let createdBlobUrl: string | null = null;
    setLoading(true);

    fetch(src, { credentials: 'include' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.blob();
      })
      .then((blob) => {
        if (cancelled) return;
        createdBlobUrl = URL.createObjectURL(blob);
        setResolvedUrl(createdBlobUrl);
      })
      .catch(() => {
        if (!cancelled) setResolvedUrl(src);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      if (createdBlobUrl) URL.revokeObjectURL(createdBlobUrl);
    };
  }, [src]);

  return { resolvedUrl, loading };
}

export function WhatsAppVoicePlayer({
  src,
  isOutgoing,
}: {
  src: string;
  isOutgoing: boolean;
}) {
  const { resolvedUrl, loading } = useAuthenticatedMediaUrl(src);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [playbackRate, setPlaybackRate] = useState<1 | 1.5 | 2>(1);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    setIsPlaying(false);
    setCurrentTime(0);
    setLoadError(false);
  }, [resolvedUrl]);

  const progress = duration > 0 ? Math.min(1, currentTime / duration) : 0;

  const togglePlay = async () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (isPlaying) {
      audio.pause();
      setIsPlaying(false);
    } else {
      try {
        audio.playbackRate = playbackRate;
        await audio.play();
        setIsPlaying(true);
      } catch {
        setLoadError(true);
      }
    }
  };

  const cycleSpeed = () => {
    const next: 1 | 1.5 | 2 = playbackRate === 1 ? 1.5 : playbackRate === 1.5 ? 2 : 1;
    setPlaybackRate(next);
    if (audioRef.current) audioRef.current.playbackRate = next;
  };

  const handleSeek = (ratio: number) => {
    const audio = audioRef.current;
    if (!audio || !duration) return;
    audio.currentTime = ratio * duration;
    setCurrentTime(audio.currentTime);
  };

  const activeBarCount = useMemo(() => Math.round(progress * WAVEFORM_BARS.length), [progress]);

  return (
    <div className="flex items-center gap-2.5 min-w-[235px] max-w-[290px] py-1">
      {resolvedUrl && (
        <audio
          ref={audioRef}
          src={resolvedUrl}
          preload="metadata"
          onLoadedMetadata={(e) => {
            const d = e.currentTarget.duration;
            if (Number.isFinite(d) && d > 0) setDuration(d);
          }}
          onDurationChange={(e) => {
            const d = e.currentTarget.duration;
            if (Number.isFinite(d) && d > 0) setDuration(d);
          }}
          onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
          onEnded={() => {
            setIsPlaying(false);
            setCurrentTime(0);
          }}
          onError={() => setLoadError(true)}
        />
      )}

      <button
        type="button"
        onClick={togglePlay}
        disabled={loading || !resolvedUrl}
        className={`h-9 w-9 rounded-full flex items-center justify-center shrink-0 transition ${
          isOutgoing
            ? 'bg-emerald-700/15 text-emerald-900 hover:bg-emerald-700/25 dark:bg-white/15 dark:text-white'
            : 'bg-emerald-600 text-white hover:bg-emerald-700'
        }`}
        title={isPlaying ? 'Pause' : 'Play voice note'}
      >
        {loading ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : isPlaying ? (
          <Pause className="h-4 w-4 fill-current" />
        ) : (
          <Play className="h-4 w-4 fill-current ml-0.5" />
        )}
      </button>

      <div className="flex-1 min-w-0 space-y-1">
        <div className="flex items-center gap-[2px] h-6 cursor-pointer" aria-label="Voice waveform">
          {WAVEFORM_BARS.map((height, idx) => {
            const filled = idx < activeBarCount;
            return (
              <button
                key={idx}
                type="button"
                onClick={() => handleSeek((idx + 0.5) / WAVEFORM_BARS.length)}
                className={`flex-1 rounded-full transition-colors ${
                  filled
                    ? isOutgoing
                      ? 'bg-emerald-700 dark:bg-emerald-300'
                      : 'bg-emerald-600'
                    : isOutgoing
                    ? 'bg-emerald-900/25 dark:bg-white/25'
                    : 'bg-muted-foreground/30'
                }`}
                style={{ height: `${Math.max(20, Math.round(height * 100))}%` }}
              />
            );
          })}
        </div>

        <div className="flex items-center justify-between text-[10px] font-mono opacity-80">
          <span>{isPlaying || currentTime > 0 ? formatDuration(currentTime) : formatDuration(duration)}</span>
          <div className="flex items-center gap-1.5">
            {loadError && <span className="text-red-500">Audio unavailable</span>}
            <button
              type="button"
              onClick={cycleSpeed}
              className={`px-1.5 py-0.2 rounded-full text-[9px] font-bold ${
                isOutgoing ? 'bg-black/10 dark:bg-white/15' : 'bg-muted'
              }`}
            >
              {playbackRate}x
            </button>
          </div>
        </div>
      </div>

      <Mic className="h-3.5 w-3.5 opacity-60 shrink-0" />
    </div>
  );
}

export function AuthMediaImage({
  src,
  alt,
  onClick,
}: {
  src: string;
  alt: string;
  onClick?: (resolved: string) => void;
}) {
  const { resolvedUrl, loading } = useAuthenticatedMediaUrl(src);

  if (loading && !resolvedUrl) {
    return (
      <div className="h-40 w-56 rounded-lg bg-black/10 dark:bg-white/10 flex items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin opacity-60" />
      </div>
    );
  }

  return (
    <img
      src={resolvedUrl || src}
      alt={alt}
      onClick={() => onClick?.(resolvedUrl || src)}
      className="rounded-lg max-h-64 max-w-full object-cover cursor-pointer hover:opacity-95 transition border border-black/10 dark:border-white/10"
    />
  );
}

export function AuthMediaVideo({ src }: { src: string }) {
  const { resolvedUrl } = useAuthenticatedMediaUrl(src);
  return <video controls src={resolvedUrl || src} className="rounded-lg max-h-64 w-full bg-black" />;
}

export function AuthMediaDocument({
  src,
  filename,
  isOutgoing,
}: {
  src: string;
  filename: string;
  isOutgoing: boolean;
}) {
  const { resolvedUrl } = useAuthenticatedMediaUrl(src);
  return (
    <a
      href={resolvedUrl || src}
      download={filename}
      target="_blank"
      rel="noreferrer"
      className={`flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg border text-xs transition ${
        isOutgoing
          ? 'bg-black/5 border-black/10 hover:bg-black/10 dark:bg-white/10 dark:border-white/15'
          : 'bg-muted/50 border-border hover:bg-muted'
      }`}
    >
      <div className="flex items-center gap-2 min-w-0">
        <FileText className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
        <span className="truncate font-medium max-w-[180px]">{filename}</span>
      </div>
      <Download className="h-3.5 w-3.5 shrink-0 opacity-70" />
    </a>
  );
}
