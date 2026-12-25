import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Candle, Timeframe } from "./types";

const intervals: Record<Timeframe, string> = {
  M1: "1m", M3: "3m", M5: "5m", M15: "15m", M30: "30m", H1: "1h", H4: "4h", D1: "1d",
};

type LiveFeed = { frame: Timeframe; status: string; candles: Candle[] };

export function useBinanceCandles(enabled: boolean, frame: Timeframe, onReconnect: () => void) {
  const [feed, setFeed] = useState<LiveFeed>();
  const onReconnectRef = useRef(onReconnect);
  useLayoutEffect(() => {
    onReconnectRef.current = onReconnect;
  }, [onReconnect]);
  useEffect(() => {
    if (!enabled) {
      setFeed(undefined);
      return;
    }
    let active = true;
    let connectedOnce = false;
    let delay = 1000;
    let retry: number | undefined;
    let socket: WebSocket | undefined;
    const isHidden = () => typeof document !== "undefined" && document.hidden;
    const clearRetry = () => {
      if (retry !== undefined) {
        window.clearTimeout(retry);
        retry = undefined;
      }
    };
    const disconnectForHide = () => {
      clearRetry();
      const currentSocket = socket;
      socket = undefined;
      currentSocket?.close();
      setFeed(current => ({ frame, status: "Paused (hidden)", candles: current?.candles ?? [] }));
    };
    const connect = () => {
      if (!active || isHidden() || socket) return;
      clearRetry();
      const currentSocket = new WebSocket(`wss://data-stream.binance.vision/ws/btcusdt@kline_${intervals[frame]}`);
      socket = currentSocket;
      currentSocket.onopen = () => {
        if (!active || socket !== currentSocket) return;
        if (connectedOnce) onReconnectRef.current();
        connectedOnce = true;
        delay = 1000;
        setFeed(current => ({ frame, status: "Connected", candles: current?.candles ?? [] }));
      };
      currentSocket.onmessage = event => {
        if (!active || socket !== currentSocket) return;
        try {
          const message = JSON.parse(event.data);
          const k = message.k;
          if (message.e !== "kline" || k?.s !== "BTCUSDT" || k.i !== intervals[frame]) return;
          const candle = {
            time: Number(k.t) / 1000, open: Number(k.o), high: Number(k.h), low: Number(k.l), close: Number(k.c),
          };
          if (!Object.values(candle).every(value => Number.isFinite(value) && value > 0) ||
              !Number.isInteger(candle.time) || candle.low > Math.min(candle.open, candle.close) ||
              candle.high < Math.max(candle.open, candle.close)) return;
          setFeed(current => {
            const rows = current?.candles ?? [];
            const last = rows.at(-1);
            if (last && candle.time < last.time) return current;
            return {
              frame, status: "Live",
              candles: (last?.time === candle.time ? [...rows.slice(0, -1), candle] : [...rows, candle]).slice(-600),
            };
          });
        } catch {
          // Ignore malformed upstream messages and wait for the next candle update.
        }
      };
      currentSocket.onerror = () => {
        if (!active || socket !== currentSocket) return;
        setFeed(current => ({ frame, status: "Connection error · retrying", candles: current?.candles ?? [] }));
      };
      currentSocket.onclose = () => {
        if (!active || socket !== currentSocket) return;
        socket = undefined;
        if (isHidden()) {
          setFeed(current => ({ frame, status: "Paused (hidden)", candles: current?.candles ?? [] }));
          return;
        }
        const waitMs = Math.min(30_000, Math.round(delay * (0.75 + Math.random() * 0.5)));
        delay = Math.min(delay * 2, 30_000);
        setFeed(current => ({ frame, status: "Disconnected · retrying", candles: current?.candles ?? [] }));
        retry = window.setTimeout(connect, waitMs);
      };
    };
    const onVisibility = () => {
      if (!active) return;
      if (isHidden()) {
        disconnectForHide();
      } else if (!socket) {
        setFeed(current => ({ frame, status: "Connecting", candles: current?.candles ?? [] }));
        connect();
      }
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibility);
    }
    if (isHidden()) {
      setFeed({ frame, status: "Paused (hidden)", candles: [] });
    } else {
      setFeed({ frame, status: "Connecting", candles: [] });
      connect();
    }
    return () => {
      active = false;
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibility);
      }
      clearRetry();
      const currentSocket = socket;
      socket = undefined;
      currentSocket?.close();
    };
  }, [enabled, frame]);
  return enabled && feed?.frame === frame ? feed : undefined;
}
