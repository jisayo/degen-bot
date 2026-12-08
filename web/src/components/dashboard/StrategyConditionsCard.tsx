'use client';

import { Shield, Clock, Droplets, TrendingUp, Target, Zap, DollarSign, Lock } from 'lucide-react';

export default function StrategyConditionsCard() {
  const conditions = [
    {
      title: 'Multi-DEX Discovery & Age',
      value: '30s – 3 Days (Top 160 + Watchlist)',
      description: 'Round-robin across 7 DEX feeds (incl. PumpSwap, Raydium, Meteora) every 45s plus 15 watchlist tokens (30s–30m / 30–180m / 180m–3d).',
      icon: Clock,
      color: 'text-purple-400',
      badge: 'Active Gate',
    },
    {
      title: 'Liquidity & Market Cap',
      value: '≥ $20k Liq / ≥ $75k MC',
      description: 'Raised liquidity and market-cap floors to filter out micro-cap sniper-dumped pools.',
      icon: Droplets,
      color: 'text-blue-400',
      badge: 'Depth Floor',
    },
    {
      title: 'Liquidity / MC Ratio',
      value: '≥ 15% (5% ≥ $200k MC)',
      description: 'Standard health ratio for active Solana DEX memecoin pools.',
      icon: DollarSign,
      color: 'text-cyan-400',
      badge: 'Solana Ratio',
    },
    {
      title: 'Early Momentum & Order Flow',
      value: 'Early Momentum + 52–90% Buys',
      description: 'Tracks multi-scan volume & buyer acceleration via Watchlist, ≥$15k 1h vol, ≥50 trades, Helius verified.',
      icon: TrendingUp,
      color: 'text-emerald-400',
      badge: 'Momentum Gate',
    },
    {
      title: 'RugCheck & Holder Cap',
      value: 'LOW Risk + ≥ 95% LP Lock',
      description: 'Single holder < 11%, top 10 ≤ 40%, ≥ 95% LP locked/burned, plus DumpDetector risk score < 45.',
      icon: Shield,
      color: 'text-emerald-400',
      badge: 'Safety Check',
    },
    {
      title: 'Staged TP & 25% Hard Stop',
      value: 'TP (+50%/+100%) + 20%/15% LP',
      description: '+25% locks +10%, +50% sells 40% (+15% floor), +100% sells 25%, 35% moonbag (15% trail). 20% peak / 15% initial LP exit.',
      icon: Target,
      color: 'text-amber-400',
      badge: 'Dynamic Exit',
    },
    {
      title: 'MEV Sandwich Protection',
      value: 'Jito Private Bundles',
      description: 'Bypasses public mempool to prevent frontrunning and sandwich bots.',
      icon: Zap,
      color: 'text-indigo-400',
      badge: 'Private Route',
    },
    {
      title: 'Risk Guard & Slot Limit',
      value: '$8.33 / Slot (Max 3)',
      description: 'Allocates 16.67% ($8.33) per trade, capping total risk at 50% ($25.00) across 3 slots (50% daily loss limit).',
      icon: Lock,
      color: 'text-rose-400',
      badge: 'Risk Guard',
    },
  ];

  return (
    <div className="terminal-card rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#231f4b] flex items-center justify-between">
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wider text-zinc-100 flex items-center space-x-2">
            <Target className="w-4 h-4 text-purple-400" />
            <span>Active Strategy & Entry Conditions</span>
            <span className="px-2 py-0.5 rounded-full text-[10px] bg-emerald-950/60 text-emerald-400 font-mono border border-emerald-800">
              Live Rules
            </span>
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            Pre-trade safety gates and execution criteria enforced on every scanned Solana memecoin.
          </p>
        </div>
      </div>

      <div className="p-5 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {conditions.map((item, idx) => {
          const Icon = item.icon;
          return (
            <div
              key={idx}
              className="p-3.5 rounded-xl bg-[#0b0a1a] border border-[#231f4b] hover:border-purple-800/40 transition-all flex flex-col justify-between"
            >
              <div>
                <div className="flex items-center justify-between mb-2">
                  <div className={`p-1.5 rounded-lg bg-purple-950/40 border border-purple-800/30 ${item.color}`}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#161331] text-zinc-400 border border-[#2e265c]">
                    {item.badge}
                  </span>
                </div>
                <h3 className="text-xs font-semibold text-zinc-300">{item.title}</h3>
                <div className="text-sm font-bold font-mono text-white mt-0.5">{item.value}</div>
              </div>
              <p className="text-[11px] text-zinc-400 mt-2 leading-relaxed">
                {item.description}
              </p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
