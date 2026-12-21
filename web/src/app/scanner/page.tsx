'use client';

import { Radio, ShieldAlert, ShieldCheck, CheckCircle2, AlertTriangle, ExternalLink } from 'lucide-react';
import { formatCurrency, formatNumber, truncateAddress } from '@/lib/formatters';

export default function ScannerPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#231f4b] pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-white flex items-center space-x-2">
            <Radio className="w-5 h-5 text-purple-400 animate-pulse" />
            <span>SOLANA TOKEN RADAR & SCANNER</span>
          </h1>
          <p className="text-xs text-zinc-400 mt-1">
            Real-time candidate discovery across 7 DEX feeds &bull; 3&ndash;1440m age window &bull; Watchlist &amp; RugCheck screening
          </p>
        </div>

        <div className="flex items-center space-x-2 px-3 py-1.5 rounded-lg bg-emerald-950/40 border border-emerald-800 text-xs font-mono text-emerald-300">
          <div className="w-2 h-2 rounded-full bg-emerald-400 animate-ping" />
          <span>RADAR ACTIVE</span>
        </div>
      </div>

      {/* Filter Thresholds Info Bar */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 font-mono text-xs">
        <div className="terminal-card rounded-xl p-4">
          <span className="text-zinc-400 uppercase text-[11px]">Age Window</span>
          <div className="text-base font-bold text-zinc-100 mt-1">3 &ndash; 1440 Min</div>
          <span className="text-[10px] text-zinc-500">3–30m early, 30–180m primary, 180–1440m ext</span>
        </div>
        <div className="terminal-card rounded-xl p-4">
          <span className="text-zinc-400 uppercase text-[11px]">Min Liq / MC</span>
          <div className="text-base font-bold text-purple-300 mt-1">&gt;= 15% (8% &gt;=$200k)</div>
          <span className="text-[10px] text-zinc-500">&gt;= $20k Liq &amp; &gt;= $75k MC floor</span>
        </div>
        <div className="terminal-card rounded-xl p-4">
          <span className="text-zinc-400 uppercase text-[11px]">Min Trades &amp; Vol</span>
          <div className="text-base font-bold text-zinc-100 mt-1">&gt;= 50 (1h) / &gt;= 3 (5m)</div>
          <span className="text-[10px] text-zinc-500">&gt;= $25k 1h vol + Early Momentum</span>
        </div>
        <div className="terminal-card rounded-xl p-4">
          <span className="text-zinc-400 uppercase text-[11px]">Rug &amp; LP Lock Filter</span>
          <div className="text-base font-bold text-emerald-400 mt-1">LOW + &gt;= 95% LP Lock</div>
          <span className="text-[10px] text-zinc-500">RugCheck + DumpDetector (&lt; 45) + Helius</span>
        </div>
      </div>

      {/* Live radar explanation card */}
      <div className="terminal-card rounded-xl p-6 text-center space-y-3">
        <div className="w-12 h-12 rounded-full bg-purple-900/30 border border-purple-600/40 mx-auto flex items-center justify-center">
          <Radio className="w-6 h-6 text-purple-400 animate-pulse" />
        </div>
        <h3 className="text-base font-bold text-white">Live Parallel Scanner (Top 160 + Watchlist)</h3>
        <p className="text-xs text-zinc-400 max-w-lg mx-auto">
          The scanner runs inside the background Python bot loop (<code className="text-purple-300">src/main.py</code>), scanning up to 160 candidates every 45s across 7 DEX feeds (incl. PumpSwap, Raydium, Meteora) plus 15 active watchlist tokens. Candidates passing Early Momentum, &gt;= 95% LP lock, DumpDetector (&lt; 45), and Helius verification are routed to the 3s fast-polling paper trader.
        </p>
        <div className="pt-2">
          <span className="inline-flex items-center space-x-1.5 px-3 py-1 rounded-full text-xs font-mono bg-purple-950 border border-purple-800 text-purple-300">
            <span>Terminal status: Ready to receive real-time events</span>
          </span>
        </div>
      </div>
    </div>
  );
}
