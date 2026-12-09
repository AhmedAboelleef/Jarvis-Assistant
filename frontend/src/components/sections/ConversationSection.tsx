import { FormEvent, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Cpu,
  MessageSquarePlus,
  Mic,
  Send,
  Settings2,
  Square,
  Trash2,
  VolumeX,
  Wrench,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  AIConfigResponse,
  ChatMessageItem,
  ConversationSummary,
  ToolEventItem,
} from '../../types/api';
import type { AssistantState, NavSectionId } from '../../types/hud';
import { HudFrame } from '../hud/HudFrame';

interface ConversationSectionProps {
  assistantState: AssistantState;
  onStateChange: (state: AssistantState) => void;
  aiConfig: AIConfigResponse | null;
  onNavigate: (section: NavSectionId) => void;
  onUsageChanged?: () => void;
  isRecording?: boolean;
  isSpeaking?: boolean;
  onToggleMic?: () => void;
  onStopSpeaking?: () => void;
}

export function ConversationSection({
  assistantState,
  onStateChange,
  aiConfig,
  onNavigate,
  onUsageChanged,
  isRecording = false,
  isSpeaking = false,
  onToggleMic,
  onStopSpeaking,
}: ConversationSectionProps) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [activeStreamMeta, setActiveStreamMeta] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  const loadConversations = async () => {
    try {
      const list = await apiClient.listConversations(30);
      setConversations(list);
    } catch {
      // Ignore if backend is offline; handled by top telemetry
    }
  };

  useEffect(() => {
    void loadConversations();
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isStreaming]);

  const handleSelectConversation = async (conversationId: string) => {
    if (isStreaming) return;
    setChatError(null);
    try {
      const detail = await apiClient.getConversation(conversationId);
      setActiveConversationId(detail.id);
      setMessages(detail.messages);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : 'Failed to load conversation');
    }
  };

  const handleNewConversation = () => {
    if (isStreaming) return;
    setActiveConversationId(null);
    setMessages([]);
    setChatError(null);
    setActiveStreamMeta(null);
  };

  const handleDeleteConversation = async (conversationId: string) => {
    if (isStreaming) return;
    try {
      await apiClient.deleteConversation(conversationId);
      setConversations((prev) => prev.filter((c) => c.id !== conversationId));
      if (activeConversationId === conversationId) {
        setActiveConversationId(null);
        setMessages([]);
      }
    } catch (err) {
      setChatError(err instanceof Error ? err.message : 'Failed to delete conversation');
    }
  };

  const handleStopStream = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    onStateChange('IDLE');
  };

  const handleSend = async (e?: FormEvent) => {
    e?.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || isStreaming) return;

    setChatError(null);
    setInput('');
    setIsStreaming(true);
    onStateChange('THINKING');

    const tempUserId = Date.now();
    const tempAssistantId = tempUserId + 1;
    let resolvedConvId = activeConversationId;
    const accumulatedTools: ToolEventItem[] = [];

    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        role: 'user',
        content: trimmed,
        created_at: new Date().toISOString(),
      },
      {
        id: tempAssistantId,
        role: 'assistant',
        content: '',
        provider: aiConfig?.active_provider,
        model: aiConfig?.active_model,
        tool_events: [],
        created_at: new Date().toISOString(),
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await apiClient.streamChat(
        {
          message: trimmed,
          conversation_id: activeConversationId,
        },
        {
          onMeta: (meta) => {
            resolvedConvId = meta.conversation_id;
            setActiveConversationId(meta.conversation_id);
            setActiveStreamMeta(
              `${meta.provider} / ${meta.model}${meta.fallback_used ? ' (fallback)' : ''}`
            );
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? { ...m, provider: meta.provider, model: meta.model }
                  : m
              )
            );
          },
          onTool: (tool) => {
            onStateChange('EXECUTING');
            accumulatedTools.push(tool);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? { ...m, tool_events: [...accumulatedTools] }
                  : m
              )
            );
          },
          onDelta: (delta) => {
            onStateChange('SPEAKING');
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + delta } : m
              )
            );
          },
          onDone: (done) => {
            resolvedConvId = done.conversation_id;
            setActiveConversationId(done.conversation_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      id: done.message_id || tempAssistantId,
                      provider: done.provider,
                      model: done.model,
                      tool_events: done.tool_events,
                      usage: done.usage,
                    }
                  : m
              )
            );
            onStateChange('IDLE');
            void loadConversations();
            onUsageChanged?.();
          },
          onError: (streamErr) => {
            setChatError(streamErr.message);
            if (streamErr.conversation_id) {
              setActiveConversationId(streamErr.conversation_id);
            }
            setMessages((prev) =>
              prev.filter((m) => !(m.id === tempAssistantId && !m.content.trim()))
            );
            onStateChange('ERROR');
            void loadConversations();
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        const msg =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : err instanceof Error
              ? err.message
              : 'Failed to communicate with JARVIS AI backend';
        setChatError(msg);
        setMessages((prev) =>
          prev.filter((m) => !(m.id === tempAssistantId && !m.content.trim()))
        );
        onStateChange('ERROR');
      }
    } finally {
      abortRef.current = null;
      setIsStreaming(false);
      if (resolvedConvId) {
        void loadConversations();
      }
    }
  };

  const activeProviderStatus = aiConfig?.providers.find(
    (p) => p.provider === aiConfig.active_provider
  );
  const anyCloudConfigured = aiConfig?.providers.some(
    (p) => p.requires_api_key !== false && p.configured
  );

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Conversations Sidebar */}
      <div className="lg:col-span-4">
        <HudFrame
          tag="COMMS CHANNELS // CONTEXT"
          title="Conversations"
          rightSlot={
            <button
              type="button"
              onClick={handleNewConversation}
              disabled={isStreaming}
              className="inline-flex items-center gap-1 rounded-lg border border-cyan-400/40 bg-cyan-500/15 px-2.5 py-1 font-mono text-[11px] font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-40"
            >
              <MessageSquarePlus className="h-3.5 w-3.5" />
              New
            </button>
          }
        >
          <div className="mb-3 flex items-center justify-between rounded-xl border border-cyan-500/20 bg-slate-950/70 px-3 py-2 font-mono text-[11px]">
            <div className="min-w-0">
              <span className="text-slate-400">Active Brain: </span>
              <span className="text-cyan-300">
                {aiConfig ? `${aiConfig.active_provider} / ${aiConfig.active_model}` : 'Loading...'}
              </span>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('settings')}
              className="ml-2 inline-flex shrink-0 items-center gap-1 text-cyan-400 hover:text-cyan-200"
            >
              <Settings2 className="h-3.5 w-3.5" />
              AI Config
            </button>
          </div>

          <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
            {conversations.length === 0 ? (
              <p className="rounded-xl border border-cyan-500/15 bg-slate-950/60 p-4 text-center font-mono text-xs text-slate-500">
                No persisted conversations yet. Start typing to open a context session.
              </p>
            ) : (
              conversations.map((conv) => {
                const isActive = conv.id === activeConversationId;
                return (
                  <div
                    key={conv.id}
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 transition ${
                      isActive
                        ? 'border-cyan-400/60 bg-cyan-500/15 text-cyan-100'
                        : 'border-cyan-500/15 bg-slate-950/60 text-slate-300 hover:border-cyan-500/35'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => void handleSelectConversation(conv.id)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <p dir="auto" className="truncate text-xs font-semibold">
                        {conv.title}
                      </p>
                      <p className="mt-0.5 font-mono text-[10px] text-cyan-400/75">
                        {conv.message_count} messages
                      </p>
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete conversation ${conv.title}`}
                      onClick={() => void handleDeleteConversation(conv.id)}
                      className="rounded p-1 text-slate-500 transition hover:bg-rose-500/15 hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </HudFrame>
      </div>

      {/* Live Streaming Chat Area */}
      <div className="lg:col-span-8">
        <HudFrame
          tag={activeStreamMeta ? `STREAM // ${activeStreamMeta}` : 'JARVIS NEURAL CORE // LIVE'}
          title="AI Conversation"
          alert={assistantState === 'ERROR' || chatError !== null}
          rightSlot={
            <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-3 py-1 font-mono text-[10px] text-cyan-300">
              <Cpu className="h-3 w-3" />
              STATE: {assistantState}
            </span>
          }
        >
          {activeProviderStatus && !activeProviderStatus.configured && !anyCloudConfigured && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
                <div>
                  <p className="font-mono font-semibold text-amber-200">
                    External AI Credentials Not Configured
                  </p>
                  <p className="mt-0.5 text-amber-100/85">
                    {activeProviderStatus.message} Fallback will attempt local Ollama if running, or
                    you can configure keys in <code className="text-cyan-200">.env</code>.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onNavigate('settings')}
                className="rounded-lg border border-amber-300/40 bg-amber-400/15 px-3 py-1 font-mono text-[11px] font-semibold text-amber-100 hover:bg-amber-400/25"
              >
                Open AI Settings
              </button>
            </div>
          )}

          {chatError && (
            <div
              role="alert"
              className="mb-4 rounded-xl border border-rose-500/45 bg-rose-500/10 px-4 py-3 font-mono text-xs text-rose-200"
            >
              {chatError}
            </div>
          )}

          <div className="h-96 space-y-3 overflow-y-auto rounded-xl border border-cyan-500/20 bg-slate-950/75 p-4">
            {messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center text-center">
                <div className="flex h-12 w-12 items-center justify-center rounded-full border border-cyan-400/40 bg-cyan-500/10 text-cyan-300 shadow-hud-cyan">
                  <Bot className="h-6 w-6" />
                </div>
                <p className="mt-3 font-mono text-sm font-semibold uppercase tracking-widest text-cyan-200">
                  J.A.R.V.I.S. Ready
                </p>
                <p className="mt-1 max-w-md text-xs text-slate-400">
                  Ask in English, العربية الفصحى, or Egyptian Arabic (مصري). Conversations persist in
                  SQLite with automatic provider fallback and runtime tool support.
                </p>
              </div>
            ) : (
              messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex flex-col ${
                    msg.role === 'user' ? 'items-end' : 'items-start'
                  }`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl border px-4 py-3 text-sm leading-relaxed ${
                      msg.role === 'user'
                        ? 'border-cyan-400/45 bg-cyan-500/15 text-cyan-50'
                        : 'border-sky-500/25 bg-slate-900/85 text-slate-100'
                    }`}
                  >
                    <div className="mb-1 flex flex-wrap items-center gap-2 font-mono text-[10px] text-slate-400">
                      <span className="uppercase text-cyan-300">
                        {msg.role === 'user' ? 'YOU' : 'J.A.R.V.I.S.'}
                      </span>
                      {msg.provider && msg.model && (
                        <span>
                          · {msg.provider}/{msg.model}
                        </span>
                      )}
                      {msg.usage?.total_tokens != null && (
                        <span>· {msg.usage.total_tokens} tok</span>
                      )}
                    </div>

                    {msg.tool_events && msg.tool_events.length > 0 && (
                      <div className="mb-2 flex flex-wrap gap-1.5">
                        {msg.tool_events.map((tool, i) => (
                          <span
                            key={`${tool.name}-${i}`}
                            className="inline-flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] text-cyan-200"
                          >
                            <Wrench className="h-3 w-3" />
                            {tool.name}
                          </span>
                        ))}
                      </div>
                    )}

                    <p dir="auto" className="whitespace-pre-wrap">
                      {msg.content || (isStreaming && msg.role === 'assistant' ? 'Thinking…' : '')}
                    </p>
                  </div>
                </div>
              ))
            )}
            <div ref={endRef} />
          </div>

          <form onSubmit={handleSend} className="mt-4 flex flex-col gap-2 sm:flex-row">
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder="Message JARVIS in English, العربية, or مصري..."
              className="flex-1 resize-none rounded-xl border border-cyan-500/25 bg-slate-950/85 px-4 py-2.5 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
            />
            <div className="flex gap-2">
              {onToggleMic && (
                <button
                  type="button"
                  onClick={onToggleMic}
                  aria-label={isRecording ? 'Stop Voice Capture' : 'Voice Input'}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-xl border px-3.5 py-2.5 font-mono text-xs font-semibold transition ${
                    isRecording
                      ? 'border-cyan-300 bg-cyan-400/25 text-cyan-100'
                      : 'border-cyan-500/35 bg-slate-950/85 text-cyan-300 hover:border-cyan-400'
                  }`}
                >
                  <Mic className="h-4 w-4" />
                  {isRecording ? 'Stop' : 'Mic'}
                </button>
              )}
              {isSpeaking && onStopSpeaking && (
                <button
                  type="button"
                  onClick={onStopSpeaking}
                  aria-label="Interrupt Speech"
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-400/50 bg-rose-500/20 px-3.5 py-2.5 font-mono text-xs font-semibold text-rose-200 hover:bg-rose-500/30"
                >
                  <VolumeX className="h-4 w-4" />
                </button>
              )}
              {isStreaming ? (
                <button
                  type="button"
                  onClick={handleStopStream}
                  className="inline-flex items-center justify-center gap-2 rounded-xl border border-rose-400/50 bg-rose-500/20 px-4 py-2.5 font-mono text-xs font-semibold text-rose-200 transition hover:bg-rose-500/30"
                >
                  <Square className="h-4 w-4" />
                  Stop
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!input.trim()}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-400 px-5 py-2.5 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-40"
                >
                  <Send className="h-4 w-4" />
                  Send
                </button>
              )}
            </div>
          </form>
        </HudFrame>
      </div>
    </div>
  );
}
