import { FormEvent, useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpenCheck,
  Brain,
  CheckCircle2,
  ExternalLink,
  FileSearch,
  Globe,
  HelpCircle,
  History,
  RefreshCw,
  Search,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type { WebResearchRecordItem, WebSearchStatusResponse } from '../../types/api';
import { HudFrame } from '../hud/HudFrame';

export function WebIntelligenceSection() {
  const [webStatus, setWebStatus] = useState<WebSearchStatusResponse | null>(null);
  const [history, setHistory] = useState<WebResearchRecordItem[]>([]);
  const [activeResult, setActiveResult] = useState<WebResearchRecordItem | null>(null);

  const [mode, setMode] = useState<'search' | 'research' | 'summarize'>('search');
  const [queryInput, setQueryInput] = useState('');
  const [freshness, setFreshness] = useState<'all' | 'day' | 'week' | 'month' | 'year'>('week');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadWebState = useCallback(async () => {
    try {
      const [statusRes, histRes] = await Promise.all([
        apiClient.getWebStatus(),
        apiClient.listWebHistory(20),
      ]);
      setWebStatus(statusRes);
      setHistory(histRes.history);
      if (!activeResult && histRes.history.length > 0) {
        const firstSuccess = histRes.history.find((item) => item.status === 'success');
        if (firstSuccess) {
          setActiveResult(firstSuccess);
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to reach Web Intelligence service.');
    }
  }, [activeResult]);

  useEffect(() => {
    void loadWebState();
  }, [loadWebState]);

  const handleProviderChange = async (providerId: string) => {
    setErrorMsg(null);
    setNotice(null);
    try {
      const updated = await apiClient.updateWebConfig({ active_provider: providerId });
      setWebStatus(updated);
      setNotice(`Active search provider set to '${updated.active_provider}'.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update search provider.');
    }
  };

  const handleRun = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = queryInput.trim();
    if (!cleaned) return;
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      let res: WebResearchRecordItem;
      if (mode === 'summarize') {
        res = await apiClient.summarizeWebpage(cleaned);
      } else if (mode === 'research') {
        res = await apiClient.researchWebQuestion({
          question: cleaned,
          freshness,
          max_results: 5,
          fetch_top_pages: 1,
        });
      } else {
        res = await apiClient.searchWeb({
          query: cleaned,
          freshness,
        });
      }
      setActiveResult(res);
      await loadWebState();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Web Intelligence request failed.');
      }
      await loadWebState();
    } finally {
      setBusy(false);
    }
  };

  const handleQuickSummarizeUrl = async (url: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await apiClient.summarizeWebpage(url);
      setActiveResult(res);
      setNotice(`Summarized ${url}`);
      await loadWebState();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      }
    } finally {
      setBusy(false);
    }
  };

  const operational = Boolean(webStatus?.operational);

  return (
    <div className="space-y-6">
      {/* Search Provider Availability Banner */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl border p-4 ${
          operational
            ? 'border-cyan-500/30 bg-slate-950/75'
            : 'border-amber-400/50 bg-amber-950/25'
        }`}
      >
        <div className="flex items-center gap-3">
          <div
            className={`flex h-11 w-11 items-center justify-center rounded-xl border ${
              operational
                ? 'border-cyan-400/40 bg-cyan-500/15 text-cyan-300'
                : 'border-amber-400/45 bg-amber-500/15 text-amber-300'
            }`}
          >
            {operational ? <CheckCircle2 className="h-5 w-5" /> : <AlertTriangle className="h-5 w-5" />}
          </div>
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-cyan-300">
              WEB INTELLIGENCE // GROUNDED SEARCH &amp; SUMMARIZATION
            </p>
            <h3 className="text-base font-semibold text-white">
              {operational
                ? `Search Provider Active (${webStatus?.active_provider})`
                : 'Web Search Unavailable — Configure a Search Provider in .env'}
            </h3>
            <p className="mt-0.5 font-mono text-[11px] text-slate-300">
              {webStatus?.message ?? 'Checking search provider configuration...'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Search Provider"
            value={webStatus?.active_provider ?? 'tavily'}
            onChange={(e) => void handleProviderChange(e.target.value)}
            className="rounded-xl border border-cyan-500/30 bg-slate-900/90 px-3 py-2 font-mono text-xs text-cyan-100"
          >
            <option value="tavily">Tavily Search API</option>
            <option value="brave">Brave Search API</option>
            <option value="serper">Serper (Google)</option>
            <option value="searxng">SearXNG (Self-Hosted)</option>
            <option value="none">Disabled (None)</option>
          </select>
          <button
            type="button"
            onClick={() => void loadWebState()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/30 bg-slate-900/80 px-3 py-2 font-mono text-xs text-cyan-200"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* Query / URL Bar */}
      <HudFrame tag="LIVE RESEARCH CONSOLE" title="Search, Research & Webpage Summarization">
        <form onSubmit={(e) => void handleRun(e)} className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {(
              [
                ['search', 'Web Search', Search],
                ['research', 'Research Question', BookOpenCheck],
                ['summarize', 'Summarize Webpage URL', FileSearch],
              ] as const
            ).map(([m, label, Icon]) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 font-mono text-xs ${
                  mode === m
                    ? 'border-cyan-400/55 bg-cyan-500/20 text-cyan-100'
                    : 'border-slate-700 bg-slate-900/60 text-slate-400 hover:text-cyan-200'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          <div className="grid gap-2 sm:grid-cols-12">
            <input
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder={
                mode === 'summarize'
                  ? 'Enter public https:// webpage URL to summarize...'
                  : mode === 'research'
                    ? 'Ask a research question requiring verified facts & citations...'
                    : 'Search the internet for recent information...'
              }
              className="rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3 py-2.5 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400 sm:col-span-8"
            />
            {mode !== 'summarize' && (
              <select
                aria-label="Search Freshness"
                value={freshness}
                onChange={(e) =>
                  setFreshness(e.target.value as 'all' | 'day' | 'week' | 'month' | 'year')
                }
                className="rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3 py-2.5 font-mono text-xs text-slate-100 sm:col-span-2"
              >
                <option value="all">Any time</option>
                <option value="day">Past 24h</option>
                <option value="week">Past week</option>
                <option value="month">Past month</option>
                <option value="year">Past year</option>
              </select>
            )}
            <button
              type="submit"
              disabled={busy}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl border border-cyan-400/50 bg-cyan-500/20 px-4 py-2.5 font-mono text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30 disabled:opacity-40 ${
                mode === 'summarize' ? 'sm:col-span-4' : 'sm:col-span-2'
              }`}
            >
              <Globe className="h-3.5 w-3.5" />
              {busy ? 'Running...' : mode === 'summarize' ? 'Summarize' : mode === 'research' ? 'Research' : 'Search'}
            </button>
          </div>
        </form>

        {notice && (
          <div className="mt-3 rounded-xl border border-emerald-400/35 bg-emerald-500/10 px-3.5 py-2 font-mono text-xs text-emerald-200">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="mt-3 rounded-xl border border-red-400/40 bg-red-500/15 px-3.5 py-2 font-mono text-xs text-red-200">
            {errorMsg}
          </div>
        )}
      </HudFrame>

      {/* Search Results & Epistemic Breakdown Panel */}
      {activeResult && (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Epistemic Breakdown: Retrieved Facts vs AI Reasoning vs Unverified */}
          <div className="space-y-6 lg:col-span-7">
            <HudFrame
              tag={`EPISTEMIC BREAKDOWN // ${activeResult.mode.toUpperCase()}`}
              title="Facts vs AI Reasoning vs Unverified Gaps"
            >
              <div className="space-y-4">
                <div>
                  <h4 className="mb-2 flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider text-emerald-300">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Retrieved Facts ({activeResult.retrieved_facts.length})
                  </h4>
                  <ul className="space-y-2">
                    {activeResult.retrieved_facts.map((item, idx) => (
                      <li
                        key={`${item.source_url}-${idx}`}
                        className="rounded-xl border border-emerald-500/20 bg-emerald-950/15 p-3 text-xs text-slate-200"
                      >
                        <p className="leading-relaxed">{item.fact}</p>
                        <a
                          href={item.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] text-cyan-300 hover:underline"
                        >
                          Source: {item.source_title} <ExternalLink className="h-2.5 w-2.5" />
                        </a>
                      </li>
                    ))}
                    {activeResult.retrieved_facts.length === 0 && (
                      <li className="font-mono text-xs text-slate-400">
                        No verifiable facts retrieved.
                      </li>
                    )}
                  </ul>
                </div>

                {activeResult.ai_reasoning && (
                  <div className="rounded-xl border border-cyan-500/25 bg-cyan-950/20 p-3.5">
                    <h4 className="mb-1.5 flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider text-cyan-300">
                      <Brain className="h-3.5 w-3.5" />
                      AI-Generated Reasoning
                    </h4>
                    <p className="text-xs leading-relaxed text-slate-200">
                      {activeResult.ai_reasoning}
                    </p>
                  </div>
                )}

                <div className="rounded-xl border border-amber-400/30 bg-amber-950/20 p-3.5">
                  <h4 className="mb-1.5 flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider text-amber-300">
                    <HelpCircle className="h-3.5 w-3.5" />
                    Unverified Information &amp; Caveats
                  </h4>
                  <ul className="list-disc space-y-1 pl-4 text-xs text-amber-100/90">
                    {activeResult.unverified_information.map((gap, idx) => (
                      <li key={idx}>{gap}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </HudFrame>
          </div>

          {/* Search Results / Sources Panel */}
          <div className="space-y-6 lg:col-span-5">
            <HudFrame
              tag={`SOURCES // ${activeResult.provider ?? 'NONE'}`}
              title={`Search Results (${activeResult.sources.length})`}
            >
              <div className="space-y-3">
                {activeResult.sources.map((src, idx) => (
                  <div
                    key={`${src.url}-${idx}`}
                    className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-semibold text-cyan-200 hover:underline"
                      >
                        {src.title}
                        <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                      <span className="shrink-0 rounded border border-cyan-500/20 bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[9px] text-cyan-300">
                        {src.domain}
                      </span>
                    </div>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">
                      {src.snippet || 'No excerpt returned.'}
                    </p>
                    <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-slate-500">
                      <span>{src.published_at ?? 'Date unspecified'}</span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleQuickSummarizeUrl(src.url)}
                        className="rounded border border-cyan-400/35 bg-cyan-500/10 px-2 py-0.5 text-cyan-200 hover:bg-cyan-500/20"
                      >
                        Summarize Page
                      </button>
                    </div>
                  </div>
                ))}
                {activeResult.sources.length === 0 && (
                  <p className="font-mono text-xs text-slate-400">No source links returned.</p>
                )}
              </div>
            </HudFrame>
          </div>
        </div>
      )}

      {/* Provider Credentials & Research History */}
      <div className="grid gap-6 lg:grid-cols-2">
        <HudFrame tag="PROVIDER READINESS" title="Configured Search Providers">
          <div className="space-y-2 font-mono text-xs">
            {(webStatus?.providers ?? []).map((p) => (
              <div
                key={p.id}
                className="flex items-center justify-between rounded-xl border border-cyan-500/15 bg-slate-950/65 px-3 py-2"
              >
                <div>
                  <div className="text-slate-200">{p.display_name}</div>
                  <div className="text-[10px] text-slate-500">
                    Env: {p.required_env_vars.join(', ')}
                  </div>
                </div>
                <span className={p.configured ? 'text-emerald-300' : 'text-amber-300'}>
                  {p.configured ? 'CONFIGURED' : 'NOT CONFIGURED'}
                </span>
              </div>
            ))}
          </div>
        </HudFrame>

        <HudFrame tag="AUDIT LOG" title="Recent Search & Research History">
          <div className="max-h-56 space-y-2 overflow-y-auto">
            {history.map((h) => (
              <button
                key={h.id}
                type="button"
                onClick={() => h.status === 'success' && setActiveResult(h)}
                className="flex w-full items-center justify-between gap-2 rounded-xl border border-cyan-500/15 bg-slate-950/60 px-3 py-2 text-left font-mono text-xs hover:border-cyan-400/40"
              >
                <div className="min-w-0 flex-1 truncate text-slate-200">
                  <History className="mr-1.5 inline h-3 w-3 text-cyan-400" />
                  [{h.mode}] {h.query}
                </div>
                <span
                  className={`shrink-0 text-[10px] ${
                    h.status === 'success' ? 'text-emerald-300' : 'text-amber-300'
                  }`}
                >
                  {h.status} ({h.sources.length} src)
                </span>
              </button>
            ))}
            {history.length === 0 && (
              <p className="font-mono text-xs text-slate-400">No search history recorded yet.</p>
            )}
          </div>
        </HudFrame>
      </div>
    </div>
  );
}
