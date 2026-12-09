import { FormEvent, useCallback, useEffect, useState } from 'react';
import {
  BrainCircuit,
  Check,
  Database,
  Edit3,
  PlusCircle,
  Search,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  ConversationHistoryMatch,
  MemoryCategory,
  MemoryItem,
  MemorySettings,
} from '../../types/api';
import { HudFrame } from '../hud/HudFrame';

type MemoryFilterTab = 'all' | MemoryCategory | 'history';

interface MemorySectionProps {
  memorySettings: MemorySettings | null;
  onMemorySettingsUpdated: (next: MemorySettings) => void;
}

const TABS: { id: MemoryFilterTab; label: string }[] = [
  { id: 'all', label: 'All Memories' },
  { id: 'preference', label: 'Preferences' },
  { id: 'fact', label: 'Approved Facts' },
  { id: 'project', label: 'Project Info' },
  { id: 'conversation', label: 'Conversation Notes' },
  { id: 'history', label: 'Chat History' },
];

export function MemorySection({
  memorySettings,
  onMemorySettingsUpdated,
}: MemorySectionProps) {
  const [activeTab, setActiveTab] = useState<MemoryFilterTab>('all');
  const [query, setQuery] = useState('');
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [historyMatches, setHistoryMatches] = useState<ConversationHistoryMatch[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Add memory form
  const [newCategory, setNewCategory] = useState<MemoryCategory>('preference');
  const [newKey, setNewKey] = useState('');
  const [newContent, setNewContent] = useState('');
  const [newImportance, setNewImportance] = useState(7);
  const [saving, setSaving] = useState(false);

  // Edit memory state
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editContent, setEditContent] = useState('');
  const [editImportance, setEditImportance] = useState(5);

  const loadMemories = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (activeTab === 'history') {
        const rows = await apiClient.searchConversationHistory(query.trim(), 20);
        setHistoryMatches(rows);
      } else {
        const categoryParam = activeTab === 'all' ? undefined : activeTab;
        const rows = query.trim()
          ? await apiClient.searchMemories(query.trim(), categoryParam, 30)
          : await apiClient.listMemories(categoryParam, 100);
        setMemories(rows);
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : 'Failed to load memories'
      );
    } finally {
      setLoading(false);
    }
  }, [activeTab, query]);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const handleToggleSetting = async (
    key: 'memory_enabled' | 'semantic_search_enabled',
    value: boolean
  ) => {
    setError(null);
    try {
      const updated = await apiClient.updateMemorySettings({ [key]: value });
      onMemorySettingsUpdated(updated);
      setNotice(
        key === 'memory_enabled'
          ? `Long-term memory ${updated.memory_enabled ? 'enabled' : 'disabled'}.`
          : `Local semantic vector search ${updated.semantic_search_enabled ? 'enabled' : 'disabled'}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update memory setting');
    }
  };

  const handleSaveNewMemory = async (e: FormEvent) => {
    e.preventDefault();
    if (!newContent.trim() || saving) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiClient.saveMemory({
        category: newCategory,
        memory_key: newKey.trim() || undefined,
        content: newContent.trim(),
        importance: newImportance,
        approved: true,
        source: 'user',
      });
      setNewContent('');
      setNewKey('');
      setNotice(
        res.deduplicated
          ? `Existing memory ${res.action} (duplicate prevented).`
          : 'Memory saved to SQLite and indexed.'
      );
      await loadMemories();
      const latestSettings = await apiClient.getMemorySettings();
      onMemorySettingsUpdated(latestSettings);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Failed to save memory'
      );
    } finally {
      setSaving(false);
    }
  };

  const handleStartEdit = (item: MemoryItem) => {
    setEditingId(item.id);
    setEditContent(item.content);
    setEditImportance(item.importance);
  };

  const handleConfirmEdit = async (memoryId: number) => {
    if (!editContent.trim()) return;
    setError(null);
    try {
      await apiClient.updateMemory(memoryId, {
        content: editContent.trim(),
        importance: editImportance,
      });
      setEditingId(null);
      setNotice(`Memory #${memoryId} updated.`);
      await loadMemories();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update memory');
    }
  };

  const handleToggleApproved = async (item: MemoryItem) => {
    setError(null);
    try {
      await apiClient.updateMemory(item.id, { approved: !item.approved });
      await loadMemories();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update approval');
    }
  };

  const handleDeleteMemory = async (memoryId: number) => {
    setError(null);
    try {
      await apiClient.deleteMemory(memoryId);
      setMemories((prev) => prev.filter((m) => m.id !== memoryId));
      setNotice(`Memory #${memoryId} deleted.`);
      const latestSettings = await apiClient.getMemorySettings();
      onMemorySettingsUpdated(latestSettings);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete memory');
    }
  };

  return (
    <div className="space-y-6">
      {/* Memory Controls & Settings Banner */}
      <HudFrame
        tag="MEMORY CORTEX // SQLITE + LOCAL VECTOR DB"
        title="Memory Controls & Privacy"
        rightSlot={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              role="switch"
              aria-label="Enable Long-Term Memory"
              aria-checked={memorySettings?.memory_enabled ?? true}
              onClick={() =>
                void handleToggleSetting(
                  'memory_enabled',
                  !(memorySettings?.memory_enabled ?? true)
                )
              }
              className={`rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                (memorySettings?.memory_enabled ?? true)
                  ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                  : 'border-rose-500/50 bg-rose-500/15 text-rose-200'
              }`}
            >
              MEMORY: {(memorySettings?.memory_enabled ?? true) ? 'ENABLED' : 'DISABLED'}
            </button>

            <button
              type="button"
              role="switch"
              aria-label="Enable Semantic Vector Search"
              aria-checked={memorySettings?.semantic_search_enabled ?? true}
              onClick={() =>
                void handleToggleSetting(
                  'semantic_search_enabled',
                  !(memorySettings?.semantic_search_enabled ?? true)
                )
              }
              className={`rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                (memorySettings?.semantic_search_enabled ?? true)
                  ? 'border-sky-400 bg-sky-500/20 text-sky-200'
                  : 'border-slate-700 bg-slate-900 text-slate-400'
              }`}
            >
              VECTOR SEARCH: {(memorySettings?.semantic_search_enabled ?? true) ? 'ON' : 'OFF'} (
              {memorySettings?.vector_index_count ?? 0})
            </button>
          </div>
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan-500/20 bg-slate-950/70 px-4 py-2.5 text-xs text-slate-300">
          <span className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-cyan-400" />
            Secret Guard Active: API keys, passwords, tokens, and credentials are strictly blocked
            from memory storage.
          </span>
          {notice && <span className="font-mono text-[11px] text-cyan-300">{notice}</span>}
        </div>

        {error && (
          <div
            role="alert"
            className="mt-3 rounded-xl border border-rose-500/45 bg-rose-500/10 px-4 py-2.5 font-mono text-xs text-rose-200"
          >
            {error}
          </div>
        )}
      </HudFrame>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Save / Upsert Memory Form */}
        <div className="lg:col-span-4">
          <HudFrame tag="PERSIST // DEDUPLICATED" title="Store Memory">
            <form onSubmit={handleSaveNewMemory} className="space-y-3">
              <label className="block">
                <span className="font-mono text-[11px] text-cyan-300">Category</span>
                <select
                  aria-label="Memory Category"
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value as MemoryCategory)}
                  className="mt-1.5 w-full rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                >
                  <option value="preference">User Preference</option>
                  <option value="fact">Approved Fact</option>
                  <option value="project">Project Info</option>
                  <option value="conversation">Conversation Note</option>
                </select>
              </label>

              <label className="block">
                <span className="font-mono text-[11px] text-cyan-300">
                  Key (optional, upserts on match)
                </span>
                <input
                  type="text"
                  value={newKey}
                  onChange={(e) => setNewKey(e.target.value)}
                  placeholder="e.g. preferred_language"
                  className="mt-1.5 w-full rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3 py-2 font-mono text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
                />
              </label>

              <label className="block">
                <span className="font-mono text-[11px] text-cyan-300">Memory Content</span>
                <textarea
                  rows={3}
                  value={newContent}
                  onChange={(e) => setNewContent(e.target.value)}
                  placeholder="e.g. User prefers concise answers in Egyptian Arabic or English..."
                  className="mt-1.5 w-full resize-none rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
                />
              </label>

              <label className="block">
                <div className="flex items-center justify-between font-mono text-[11px]">
                  <span className="text-cyan-300">Importance</span>
                  <span className="text-slate-300">{newImportance} / 10</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={10}
                  value={newImportance}
                  onChange={(e) => setNewImportance(Number(e.target.value))}
                  className="mt-1.5 w-full accent-cyan-400"
                />
              </label>

              <button
                type="submit"
                disabled={saving || !newContent.trim()}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-400 px-4 py-2.5 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-40"
              >
                <PlusCircle className="h-4 w-4" />
                {saving ? 'Storing...' : 'Save Memory'}
              </button>
            </form>
          </HudFrame>
        </div>

        {/* Inspect, Search, Edit & Delete Memories */}
        <div className="lg:col-span-8">
          <HudFrame tag="INSPECT & SEARCH // HYBRID" title="Memory Bank">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
                {TABS.map((tab) => {
                  const active = tab.id === activeTab;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setActiveTab(tab.id)}
                      className={`rounded-lg border px-2.5 py-1.5 font-mono text-[11px] transition ${
                        active
                          ? 'border-cyan-400 bg-cyan-500/15 text-cyan-200 shadow-hud-cyan'
                          : 'border-cyan-500/20 bg-slate-950/70 text-slate-400 hover:text-cyan-200'
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              <div className="relative w-full sm:w-64">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-cyan-400/70" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search memories..."
                  className="w-full rounded-xl border border-cyan-500/25 bg-slate-950/85 py-2 pl-9 pr-3 text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
                />
              </div>
            </div>

            {loading ? (
              <p className="py-12 text-center font-mono text-xs text-cyan-300">
                Querying memory cortex...
              </p>
            ) : activeTab === 'history' ? (
              historyMatches.length === 0 ? (
                <p className="py-12 text-center font-mono text-xs text-slate-500">
                  No matching conversation history entries found.
                </p>
              ) : (
                <ul className="max-h-96 space-y-2.5 overflow-y-auto pr-1">
                  {historyMatches.map((row) => (
                    <li
                      key={row.id}
                      className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3 text-xs"
                    >
                      <div className="flex items-center justify-between font-mono text-[10px] text-slate-400">
                        <span className="uppercase text-cyan-300">
                          {row.role} · conv {row.conversation_id.slice(0, 8)}
                        </span>
                        <span>{new Date(row.created_at).toLocaleString()}</span>
                      </div>
                      <p dir="auto" className="mt-1.5 text-slate-200">
                        {row.content}
                      </p>
                    </li>
                  ))}
                </ul>
              )
            ) : memories.length === 0 ? (
              <div className="flex min-h-[220px] flex-col items-center justify-center rounded-xl border border-cyan-500/20 bg-slate-950/70 p-6 text-center">
                <div className="flex h-12 w-12 items-center justify-center rounded-full border border-cyan-400/40 bg-cyan-500/10 text-cyan-300">
                  {memorySettings?.semantic_search_enabled ? (
                    <BrainCircuit className="h-6 w-6" />
                  ) : (
                    <Database className="h-6 w-6" />
                  )}
                </div>
                <p className="mt-3 font-mono text-xs uppercase tracking-widest text-cyan-200">
                  No Memories Found
                </p>
                <p className="mt-1 max-w-md text-xs text-slate-400">
                  Add user preferences, approved facts, or project details on the left, or let
                  JARVIS save approved memories during conversations.
                </p>
              </div>
            ) : (
              <ul className="max-h-96 space-y-2.5 overflow-y-auto pr-1">
                {memories.map((item) => {
                  const isEditing = editingId === item.id;
                  return (
                    <li
                      key={item.id}
                      className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                          <span className="rounded border border-cyan-500/35 bg-cyan-500/10 px-2 py-0.5 uppercase text-cyan-300">
                            {item.category}
                          </span>
                          {item.memory_key && (
                            <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-300">
                              {item.memory_key}
                            </span>
                          )}
                          <span className="text-slate-400">imp {item.importance}/10</span>
                          {item.relevance_score !== undefined && (
                            <span className="text-sky-300">
                              score {item.relevance_score.toFixed(2)}
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void handleToggleApproved(item)}
                            className={`rounded border px-2 py-0.5 font-mono text-[10px] ${
                              item.approved
                                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                                : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                            }`}
                          >
                            {item.approved ? 'APPROVED' : 'PENDING'}
                          </button>

                          <button
                            type="button"
                            aria-label={`Edit memory ${item.id}`}
                            onClick={() => handleStartEdit(item)}
                            className="rounded p-1 text-slate-400 hover:bg-cyan-500/15 hover:text-cyan-200"
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </button>

                          <button
                            type="button"
                            aria-label={`Delete memory ${item.id}`}
                            onClick={() => void handleDeleteMemory(item.id)}
                            className="rounded p-1 text-slate-400 hover:bg-rose-500/15 hover:text-rose-300"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>

                      {isEditing ? (
                        <div className="mt-2.5 space-y-2">
                          <textarea
                            rows={2}
                            value={editContent}
                            onChange={(e) => setEditContent(e.target.value)}
                            className="w-full rounded-lg border border-cyan-400/50 bg-slate-900 p-2 text-xs text-slate-100 outline-none"
                          />
                          <div className="flex items-center justify-between gap-2">
                            <input
                              type="number"
                              min={1}
                              max={10}
                              value={editImportance}
                              onChange={(e) => setEditImportance(Number(e.target.value))}
                              className="w-20 rounded border border-cyan-500/25 bg-slate-900 px-2 py-1 font-mono text-xs text-slate-100"
                            />
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                onClick={() => void handleConfirmEdit(item.id)}
                                className="inline-flex items-center gap-1 rounded-lg bg-cyan-400 px-2.5 py-1 font-mono text-[10px] font-semibold text-slate-950"
                              >
                                <Check className="h-3 w-3" /> Save
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingId(null)}
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 font-mono text-[10px] text-slate-300"
                              >
                                <X className="h-3 w-3" /> Cancel
                              </button>
                            </div>
                          </div>
                        </div>
                      ) : (
                        <p dir="auto" className="mt-2 text-slate-100">
                          {item.content}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </HudFrame>
        </div>
      </div>
    </div>
  );
}
