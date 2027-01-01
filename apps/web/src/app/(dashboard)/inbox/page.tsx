'use client';

import React, { useState, useMemo, useEffect, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch, API_URL } from '@/lib/api';
import { useAuth } from '@/lib/auth-context';
import { useRouter } from 'next/navigation';
import {
  Button,
  Input,
  Textarea,
  StatusBadge,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  LoadingState,
  EmptyState,
  formatDate,
} from '@shaliach/ui';
import {
  WhatsAppVoicePlayer,
  AuthMediaImage,
  AuthMediaVideo,
  AuthMediaDocument,
} from '@/components/whatsapp-media';
import {
  Send,
  Sparkles,
  Mail,
  ShieldBan,
  ShieldCheck,
  Paperclip,
  MessageSquare,
  ArrowLeft,
  Plus,
  Search,
  RefreshCw,
  Copy,
  Check,
  CheckCheck,
  Clock,
  AlertCircle,
  Briefcase,
  Trash2,
  Video,
  Bot,
  UserCheck,
  PhoneCall,
  Mic,
  Globe,
  MapPin,
  Target,
  LayoutTemplate,
  MousePointerClick,
  Smile,
  Reply,
  X,
  ChevronDown,
  Info,
  Image as ImageIcon,
  FileText,
  Download,
  ExternalLink,
  Save,
  User,
} from 'lucide-react';

const QUICK_EMOJIS = [
  '👋', '😊', '🙏', '👍', '🔥', '🚀', '✨', '💡',
  '✅', '📞', '📅', '💬', '🤝', '💼', '💰', '🎉',
  '❤️', '🙌', '👌', '⚡',
];

const REACTION_EMOJIS = ['👍', '❤️', '🙏', '🔥', '😂', '😮'];

const VIEW_TABS = [
  { id: 'ALL', label: 'All' },
  { id: 'UNREAD', label: 'Unread' },
  { id: 'AI', label: 'AI' },
  { id: 'HUMAN', label: 'Human' },
  { id: 'QUALIFIED', label: 'Qualified' },
  { id: 'FOLLOW_UPS', label: 'Follow-ups' },
  { id: 'CLOSED', label: 'Closed' },
];

const getLeadDisplayName = (lead: any, fallbackEmail?: string) => {
  if (!lead) {
    if (fallbackEmail) {
      const prefix = fallbackEmail.split('@')[0];
      return prefix.replace(/[._-]/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());
    }
    return 'Prospect';
  }
  const isGeneric =
    !lead.businessName ||
    lead.businessName.toLowerCase().includes('.com') ||
    lead.businessName.toLowerCase() === 'unknown business' ||
    lead.businessName.toLowerCase() === 'prospect business';

  if (lead.firstName && !isGeneric) return `${lead.firstName} (${lead.businessName})`;
  if (!isGeneric) return lead.businessName;
  if (lead.firstName) return lead.firstName;
  if (lead.whatsappNumber) return lead.whatsappNumber;
  if (lead.email) {
    const prefix = lead.email.split('@')[0];
    return prefix.replace(/[._-]/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());
  }
  return 'Prospect';
};

const getInitials = (name: string) => {
  if (!name) return 'P';
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
};

const formatBubbleTime = (iso?: string | null) => {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
};

const formatDateDivider = (ts: number) => {
  const d = new Date(ts);
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfMsg = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOfToday - startOfMsg) / 86400000);
  if (diffDays === 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
};

const formatTimer = (sec: number) => {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${s < 10 ? '0' : ''}${s}`;
};

function stripHtmlClientFallback(raw?: string | null): string {
  if (!raw) return '';
  const trimmed = raw.trim();
  if (!/<(?:html|head|body|style|div|table|tr|td|p|br|span|a)\b/i.test(trimmed)) {
    return trimmed;
  }
  return trimmed
    .replace(/<(style|script|head)[^>]*>[\s\S]*?<\/\1>/gi, '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|tr|li|h[1-6]|blockquote)>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/[ \t]+/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

async function compressImageForWhatsApp(file: File): Promise<File> {
  if (!file.type.startsWith('image/') || file.type === 'image/gif' || file.size <= 350 * 1024) {
    return file;
  }
  return new Promise((resolve) => {
    const img = document.createElement('img');
    const objectUrl = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(objectUrl);
      const maxDim = 1600;
      let { width, height } = img;
      if (width > maxDim || height > maxDim) {
        const scale = Math.min(maxDim / width, maxDim / height);
        width = Math.round(width * scale);
        height = Math.round(height * scale);
      }
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      if (!ctx) {
        resolve(file);
        return;
      }
      ctx.drawImage(img, 0, 0, width, height);
      canvas.toBlob(
        (blob) => {
          if (!blob || blob.size >= file.size) {
            resolve(file);
            return;
          }
          const cleanName = file.name.replace(/\.[^.]+$/, '') + '.jpg';
          resolve(new File([blob], cleanName, { type: 'image/jpeg' }));
        },
        'image/jpeg',
        0.82
      );
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      resolve(file);
    };
    img.src = objectUrl;
  });
}

function getSupportedRecorderMime(): string {
  if (typeof MediaRecorder === 'undefined') return 'audio/webm';
  const candidates = [
    'audio/ogg;codecs=opus',
    'audio/webm;codecs=opus',
    'audio/mp4',
    'audio/webm',
  ];
  for (const c of candidates) {
    if (MediaRecorder.isTypeSupported(c)) return c;
  }
  return 'audio/webm';
}

export default function InboxPage() {
  const { user } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [viewFilter, setViewFilter] = useState('ALL');
  const [channelFilter, setChannelFilter] = useState<'ALL' | 'WHATSAPP' | 'EMAIL'>('ALL');
  const [searchQuery, setSearchQuery] = useState('');

  // Responsive Profile Panel (hidden on mobile/tablet until user taps Info; open by default on xl+)
  const [showDesktopProfile, setShowDesktopProfile] = useState(true);
  const [mobileProfileOpen, setMobileProfileOpen] = useState(false);
  const [profileTab, setProfileTab] = useState<'details' | 'media'>('details');
  const [notesDraft, setNotesDraft] = useState('');
  const [notesSavedToast, setNotesSavedToast] = useState(false);

  // In-chat Search & Menus
  const [showThreadSearch, setShowThreadSearch] = useState(false);
  const [threadSearchQuery, setThreadSearchQuery] = useState('');
  const [showNewMenu, setShowNewMenu] = useState(false);
  const [showAttachMenu, setShowAttachMenu] = useState(false);
  const [reactingMessageId, setReactingMessageId] = useState<string | null>(null);
  const [expandedHtmlEmails, setExpandedHtmlEmails] = useState<Record<string, boolean>>({});
  const [expandedQuotes, setExpandedQuotes] = useState<Record<string, boolean>>({});
  const [copiedContact, setCopiedContact] = useState(false);

  // Composer State
  const [replySubject, setReplySubject] = useState('');
  const [replyBody, setReplyBody] = useState('');
  const [replyingToMsg, setReplyingToMsg] = useState<any | null>(null);
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [targetCrmStage, setTargetCrmStage] = useState('INTERESTED');

  // Optimistic Messages
  const [optimisticMessages, setOptimisticMessages] = useState<Record<string, any[]>>({});

  // Scroll management
  const messagesScrollRef = useRef<HTMLDivElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const [showScrollBottom, setShowScrollBottom] = useState(false);

  // Close open popovers/menus on Escape key & quick search shortcut (Cmd/Ctrl+K)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowNewMenu(false);
        setShowAttachMenu(false);
        setShowEmojiPicker(false);
        setReactingMessageId(null);
        setMobileProfileOpen(false);
        setLightboxImageUrl(null);
        setShowThreadSearch(false);
        setThreadSearchQuery('');
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Auto-resize composer textarea cleanly up to 120px
  useEffect(() => {
    const el = composerRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  }, [replyBody]);

  // Voice Note Recording State
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const cancelRecordingRef = useRef(false);
  const recordingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const mediaFileInputRef = useRef<HTMLInputElement | null>(null);

  // Drag & Drop / Staged Media Preview Modal
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [stagedMedia, setStagedMedia] = useState<{
    file: File;
    mediaType: 'image' | 'video' | 'document' | 'audio';
    previewUrl: string | null;
    caption: string;
  } | null>(null);

  // Image Lightbox
  const [lightboxImageUrl, setLightboxImageUrl] = useState<string | null>(null);

  // Modals
  const [isTemplateModalOpen, setIsTemplateModalOpen] = useState(false);
  const [tplName, setTplName] = useState('hello_world');
  const [tplLang, setTplLang] = useState('en_US');

  const [isInteractiveOpen, setIsInteractiveOpen] = useState(false);
  const [interactiveBody, setInteractiveBody] = useState(
    'Would you like us to prepare a quick custom preview for your business?'
  );
  const [interactiveButtons, setInteractiveButtons] = useState([
    { id: 'yes_preview', title: 'Yes, send idea' },
    { id: 'pricing_info', title: 'Share pricing' },
    { id: 'call_me', title: 'Schedule chat' },
  ]);

  const [isStartWaOpen, setIsStartWaOpen] = useState(false);
  const [newWaPhone, setNewWaPhone] = useState('');
  const [newWaName, setNewWaName] = useState('');

  const [isComposeOpen, setIsComposeOpen] = useState(false);
  const [composeTo, setComposeTo] = useState('');
  const [composeSubject, setComposeSubject] = useState('');
  const [composeBody, setComposeBody] = useState('');
  const [composeCrmStage, setComposeCrmStage] = useState('CONTACTED');

  const mainSiteUrl = process.env.NEXT_PUBLIC_MAIN_SITE_URL || 'https://fixhubtech.com';

  const { data: sysSettings } = useQuery({
    queryKey: ['system-settings'],
    queryFn: () => apiFetch('/api/settings/system'),
  });
  const globalAiAutoReply = String(sysSettings?.ai_auto_reply_enabled) === 'true';

  const toggleGlobalAiMutation = useMutation({
    mutationFn: (nextVal: boolean) =>
      apiFetch('/api/settings/system', {
        method: 'POST',
        body: JSON.stringify({ key: 'ai_auto_reply_enabled', value: nextVal ? 'true' : 'false' }),
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['system-settings'] }),
  });

  const { data: senders } = useQuery({
    queryKey: ['settings-senders'],
    queryFn: () => apiFetch('/api/settings/senders'),
  });
  const [selectedSenderId, setSelectedSenderId] = useState<string>('');
  const [composeSenderId, setComposeSenderId] = useState<string>('');

  useEffect(() => {
    if (senders && senders.length > 0) {
      const def = senders.find((s: any) => s.isDefault) || senders[0];
      if (def) {
        if (!selectedSenderId) setSelectedSenderId(def.id);
        if (!composeSenderId) setComposeSenderId(def.id);
      }
    }
  }, [senders]);

  // Real-time SSE updates (single persistent EventSource)
  const selectedConvIdRef = useRef<string | null>(selectedConversationId);
  useEffect(() => {
    selectedConvIdRef.current = selectedConversationId;
  }, [selectedConversationId]);

  useEffect(() => {
    if (!user || typeof window === 'undefined' || !('EventSource' in window)) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_URL.replace(/\/+$/, '')}/api/realtime/stream`, {
        withCredentials: true,
      });
      es.onmessage = () => {
        queryClient.invalidateQueries({ queryKey: ['conversations'] });
        if (selectedConvIdRef.current) {
          queryClient.invalidateQueries({ queryKey: ['conversation', selectedConvIdRef.current] });
        }
      };
    } catch {}
    return () => {
      es?.close();
    };
  }, [user, queryClient]);

  const {
    data: conversationsData,
    isLoading: isListLoading,
    refetch,
    isFetching,
  } = useQuery({
    queryKey: ['conversations', viewFilter, channelFilter],
    queryFn: () => apiFetch(`/api/inbox?view=${viewFilter}&channel=${channelFilter}&limit=50`),
    refetchInterval: 10000,
  });

  const { data: activeConversation, isLoading: isThreadLoading } = useQuery({
    queryKey: ['conversation', selectedConversationId],
    queryFn: () => apiFetch(`/api/inbox/${selectedConversationId}`),
    enabled: !!selectedConversationId,
  });

  const { data: waTemplates } = useQuery({
    queryKey: ['whatsapp-templates'],
    queryFn: () => apiFetch('/api/whatsapp/templates'),
    enabled: isTemplateModalOpen,
  });

  useEffect(() => {
    setReplyingToMsg(null);
    setShowEmojiPicker(false);
    setShowAttachMenu(false);
    setShowThreadSearch(false);
    setThreadSearchQuery('');
    setReactingMessageId(null);
    setProfileTab('details');
    if (activeConversation) {
      const latestInbound =
        activeConversation.inboundMessages?.[activeConversation.inboundMessages.length - 1];
      const draft =
        latestInbound?.draftReply ||
        (typeof latestInbound?.aiDraftReply === 'string' &&
        latestInbound.aiDraftReply.startsWith('{')
          ? JSON.parse(latestInbound.aiDraftReply)
          : { textBody: latestInbound?.aiDraftReply });

      setReplySubject(draft?.subject || `Re: ${activeConversation.subject}`);
      if (activeConversation.channel === 'EMAIL') {
        setReplyBody(draft?.textBody || (typeof draft === 'string' ? draft : ''));
      } else {
        setReplyBody('');
      }
      if (activeConversation.lead?.crmStatus) {
        setTargetCrmStage(activeConversation.lead.crmStatus);
      }
      setNotesDraft(activeConversation.lead?.notes || '');
    }
  }, [activeConversation?.id]);

  // Clear confirmed optimistic messages when server thread refreshes
  useEffect(() => {
    if (!activeConversation?.id) return;
    setOptimisticMessages((prev) => {
      const current = prev[activeConversation.id] || [];
      if (current.length === 0) return prev;
      const remaining = current.filter((opt) => opt.status === 'sending');
      if (remaining.length === current.length) return prev;
      return { ...prev, [activeConversation.id]: remaining };
    });
  }, [activeConversation?.whatsappMessages?.length, activeConversation?.id]);

  const scrollToBottom = (smooth = true) => {
    messagesEndRef.current?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto' });
  };

  const timeline = useMemo(() => {
    if (!activeConversation) return [];
    const waMsgs = (activeConversation.whatsappMessages || []).map((m: any) => ({
      ...m,
      sourceChannel: 'WHATSAPP',
      isOutgoing: m.direction === 'OUTBOUND',
      timestamp: new Date(m.createdAt || 0).getTime(),
    }));
    const outbox = (activeConversation.emailMessages || []).map((m: any) => ({
      ...m,
      sourceChannel: 'EMAIL',
      isOutgoing: true,
      timestamp: new Date(m.sentAt || m.createdAt || 0).getTime(),
    }));
    const inbox = (activeConversation.inboundMessages || []).map((m: any) => ({
      ...m,
      sourceChannel: 'EMAIL',
      isOutgoing: false,
      timestamp: new Date(m.receivedAt || m.createdAt || 0).getTime(),
    }));
    const opts = (optimisticMessages[activeConversation.id] || []).map((m: any) => ({
      ...m,
      sourceChannel: 'WHATSAPP',
      isOutgoing: true,
      timestamp: new Date(m.createdAt || 0).getTime(),
    }));
    return [...waMsgs, ...outbox, ...inbox, ...opts].sort((a, b) => a.timestamp - b.timestamp);
  }, [activeConversation, optimisticMessages]);

  const visibleTimeline = useMemo(() => {
    const q = threadSearchQuery.trim().toLowerCase();
    if (!q) return timeline;
    return timeline.filter(
      (m: any) =>
        (m.textBody || '').toLowerCase().includes(q) ||
        (m.subject || '').toLowerCase().includes(q) ||
        (m.mediaFilename || '').toLowerCase().includes(q)
    );
  }, [timeline, threadSearchQuery]);

  const sharedMediaItems = useMemo(() => {
    return timeline.filter((m: any) => m.mediaUrl || (m.attachments && m.attachments.length > 0));
  }, [timeline]);

  const timelineByWaId = useMemo(() => {
    const map: Record<string, any> = {};
    for (const m of timeline) {
      if (m.waMessageId) map[m.waMessageId] = m;
    }
    return map;
  }, [timeline]);

  useEffect(() => {
    if (visibleTimeline.length > 0 && !threadSearchQuery) {
      const t = setTimeout(() => scrollToBottom(false), 60);
      return () => clearTimeout(t);
    }
  }, [selectedConversationId, visibleTimeline.length, threadSearchQuery]);

  const sendEmailReplyMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch(`/api/inbox/${selectedConversationId}/reply`, {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
      setReplyBody('');
    },
    onError: (err: any) => alert(`Failed to send email reply: ${err.message}`),
  });

  const sendWaTextMutation = useMutation({
    mutationFn: (vars: { convId: string; optId: string; payload: any }) =>
      apiFetch('/api/whatsapp/send/text', {
        method: 'POST',
        body: JSON.stringify(vars.payload),
      }),
    onSuccess: (_, vars) => {
      setOptimisticMessages((prev) => ({
        ...prev,
        [vars.convId]: (prev[vars.convId] || []).filter((m) => m.id !== vars.optId),
      }));
      queryClient.invalidateQueries({ queryKey: ['conversation', vars.convId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (err: any, vars) => {
      setOptimisticMessages((prev) => ({
        ...prev,
        [vars.convId]: (prev[vars.convId] || []).map((m) =>
          m.id === vars.optId ? { ...m, status: 'failed', errorMessage: err.message } : m
        ),
      }));
    },
  });

  const sendReactionMutation = useMutation({
    mutationFn: (body: { conversationId: string; targetWaMessageId: string; emoji: string }) =>
      apiFetch('/api/whatsapp/send/reaction', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      setReactingMessageId(null);
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
    },
  });

  const sendWaTemplateMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/whatsapp/send/template', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      setIsTemplateModalOpen(false);
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (err: any) => alert(`Template send failed: ${err.message}`),
  });

  const sendInteractiveMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/whatsapp/send/interactive', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      setIsInteractiveOpen(false);
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (err: any) => alert(`Interactive send failed: ${err.message}`),
  });

  const startWaChatMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/whatsapp/start-chat', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res: any) => {
      setIsStartWaOpen(false);
      setNewWaPhone('');
      setNewWaName('');
      setChannelFilter('WHATSAPP');
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
      if (res?.conversationId) setSelectedConversationId(res.conversationId);
    },
    onError: (err: any) => alert(`Could not start WhatsApp chat: ${err.message}`),
  });

  const updateConsentMutation = useMutation({
    mutationFn: (body: { leadId: string; consentStatus: string }) =>
      apiFetch('/api/whatsapp/consent', {
        method: 'POST',
        body: JSON.stringify({ ...body, optInSource: 'INBOX_OPERATOR' }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
    },
  });

  const toggleAssignmentMutation = useMutation({
    mutationFn: ({ assignedTo, aiEnabled, reason }: any) =>
      apiFetch(`/api/inbox/${selectedConversationId}/assignment`, {
        method: 'PUT',
        body: JSON.stringify({ assignedTo, aiEnabled, reason }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
  });

  const composeMessageMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/inbox/compose', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res: any) => {
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
      setIsComposeOpen(false);
      setComposeTo('');
      setComposeSubject('');
      setComposeBody('');
      if (res?.conversationId) setSelectedConversationId(res.conversationId);
    },
    onError: (err: any) => alert(`Failed to send email: ${err.message}`),
  });

  const deleteConversationMutation = useMutation({
    mutationFn: (convId: string) => apiFetch(`/api/inbox/${convId}`, { method: 'DELETE' }),
    onSuccess: () => {
      setSelectedConversationId(null);
      setMobileProfileOpen(false);
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
  });

  const updateLeadMutation = useMutation({
    mutationFn: ({ leadId, payload }: { leadId: string; payload: any }) =>
      apiFetch(`/api/leads/${leadId}`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      }),
    onSuccess: (_, vars) => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
      if (vars.payload?.notes !== undefined) {
        setNotesSavedToast(true);
        setTimeout(() => setNotesSavedToast(false), 1800);
      }
    },
  });

  const suppressLeadMutation = useMutation({
    mutationFn: (leadId: string) =>
      apiFetch('/api/leads/bulk', {
        method: 'POST',
        body: JSON.stringify({
          leadIds: [leadId],
          action: 'SUPPRESS',
          suppressionReason: 'MANUAL_INBOX_OPT_OUT',
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
  });

  const aiGenerateMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/sales-agent/test-reply', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res: any) => {
      if (res?.replyText) setReplyBody(res.replyText);
    },
  });

  const handleSendUnifiedMessage = () => {
    if (!replyBody.trim() || !activeConversation) return;
    if (activeConversation.channel === 'WHATSAPP') {
      const convId = activeConversation.id;
      const text = replyBody.trim();
      const replyToId = replyingToMsg?.waMessageId || null;
      const optId = `opt-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

      setOptimisticMessages((prev) => ({
        ...prev,
        [convId]: [
          ...(prev[convId] || []),
          {
            id: optId,
            direction: 'OUTBOUND',
            messageType: 'text',
            textBody: text,
            replyToWaMessageId: replyToId,
            status: 'sending',
            sentBy: 'HUMAN',
            createdAt: new Date().toISOString(),
          },
        ],
      }));
      setReplyBody('');
      setReplyingToMsg(null);
      setShowEmojiPicker(false);
      setShowAttachMenu(false);

      sendWaTextMutation.mutate({
        convId,
        optId,
        payload: {
          conversationId: convId,
          text,
          replyToWaMessageId: replyToId,
        },
      });
    } else {
      sendEmailReplyMutation.mutate({
        subject: replySubject,
        bodyText: replyBody,
        bodyHtml: `<p>${replyBody.replace(/\n/g, '<br/>')}</p>`,
        crmStatus: targetCrmStage,
        senderProfileId: selectedSenderId || undefined,
      });
    }
  };

  const uploadMediaOptimistic = async (
    rawFile: File,
    forcedType?: 'image' | 'video' | 'document' | 'audio' | 'voice',
    caption?: string
  ) => {
    if (!activeConversation) return;
    const convId = activeConversation.id;
    const inferredType: 'image' | 'video' | 'document' | 'audio' | 'voice' =
      forcedType ||
      (rawFile.type.startsWith('image/')
        ? 'image'
        : rawFile.type.startsWith('video/')
        ? 'video'
        : rawFile.type.startsWith('audio/')
        ? 'audio'
        : 'document');

    const localPreviewUrl = URL.createObjectURL(rawFile);
    const optId = `opt-media-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const replyToId = replyingToMsg?.waMessageId || '';

    setOptimisticMessages((prev) => ({
      ...prev,
      [convId]: [
        ...(prev[convId] || []),
        {
          id: optId,
          direction: 'OUTBOUND',
          messageType: inferredType,
          textBody: caption || '',
          mediaUrl: localPreviewUrl,
          mediaMimeType: rawFile.type,
          mediaFilename: rawFile.name,
          replyToWaMessageId: replyToId || null,
          status: 'sending',
          sentBy: 'HUMAN',
          createdAt: new Date().toISOString(),
        },
      ],
    }));
    setReplyingToMsg(null);

    try {
      const preparedFile =
        inferredType === 'image' ? await compressImageForWhatsApp(rawFile) : rawFile;
      const fd = new FormData();
      fd.append('conversationId', convId);
      fd.append('mediaType', inferredType);
      if (caption) fd.append('caption', caption);
      if (replyToId) fd.append('replyToWaMessageId', replyToId);
      fd.append('file', preparedFile);

      await apiFetch('/api/whatsapp/send/media', { method: 'POST', body: fd });
      setOptimisticMessages((prev) => ({
        ...prev,
        [convId]: (prev[convId] || []).filter((m) => m.id !== optId),
      }));
      URL.revokeObjectURL(localPreviewUrl);
      queryClient.invalidateQueries({ queryKey: ['conversation', convId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    } catch (err: any) {
      setOptimisticMessages((prev) => ({
        ...prev,
        [convId]: (prev[convId] || []).map((m) =>
          m.id === optId ? { ...m, status: 'failed', errorMessage: err.message } : m
        ),
      }));
    }
  };

  const stageFileForPreview = (file: File) => {
    const mediaType: 'image' | 'video' | 'document' | 'audio' = file.type.startsWith('image/')
      ? 'image'
      : file.type.startsWith('video/')
      ? 'video'
      : file.type.startsWith('audio/')
      ? 'audio'
      : 'document';
    const previewUrl =
      mediaType === 'image' || mediaType === 'video' ? URL.createObjectURL(file) : null;
    setShowAttachMenu(false);
    setStagedMedia({ file, mediaType, previewUrl, caption: '' });
  };

  const startVoiceRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = getSupportedRecorderMime();
      const rec = new MediaRecorder(stream, { mimeType: mime });
      audioChunksRef.current = [];
      cancelRecordingRef.current = false;

      rec.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        if (recordingTimerRef.current) {
          clearInterval(recordingTimerRef.current);
          recordingTimerRef.current = null;
        }
        setRecordingSeconds(0);
        if (cancelRecordingRef.current || audioChunksRef.current.length === 0) return;

        const cleanMime = mime.split(';')[0];
        const blob = new Blob(audioChunksRef.current, { type: cleanMime });
        const ext = cleanMime.includes('ogg') ? 'ogg' : cleanMime.includes('mp4') ? 'm4a' : 'webm';
        const file = new File([blob], `voice-note.${ext}`, { type: cleanMime });
        await uploadMediaOptimistic(file, 'voice');
      };

      mediaRecorderRef.current = rec;
      rec.start(250);
      setIsRecording(true);
      setRecordingSeconds(0);
      recordingTimerRef.current = setInterval(() => {
        setRecordingSeconds((s) => s + 1);
      }, 1000);
    } catch (err: any) {
      alert(`Microphone access failed: ${err.message}`);
    }
  };

  const stopAndSendVoiceRecording = () => {
    cancelRecordingRef.current = false;
    mediaRecorderRef.current?.stop();
    setIsRecording(false);
  };

  const cancelVoiceRecording = () => {
    cancelRecordingRef.current = true;
    mediaRecorderRef.current?.stop();
    setIsRecording(false);
  };

  const allConversations = conversationsData?.items || [];
  const totalUnreadCount = useMemo(
    () => allConversations.reduce((sum: number, c: any) => sum + (c.unreadCount > 0 ? 1 : 0), 0),
    [allConversations]
  );
  const filteredConversations = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    return allConversations.filter((c: any) => {
      const displayName = getLeadDisplayName(c.lead).toLowerCase();
      const email = (c.lead?.email || '').toLowerCase();
      const wa = (c.lead?.whatsappNumber || c.lead?.phone || '').toLowerCase();
      const subject = (c.subject || '').toLowerCase();
      return !q || displayName.includes(q) || email.includes(q) || wa.includes(q) || subject.includes(q);
    });
  }, [allConversations, searchQuery]);

  const isWhatsApp = activeConversation?.channel === 'WHATSAPP';

  // Reusable Contact Profile & Shared Media Content (renders inside Desktop sidebar AND Mobile/Tablet slide-over drawer)
  const renderContactProfileBody = () => {
    if (!activeConversation?.lead) {
      return (
        <div className="p-6 text-center text-xs text-muted-foreground">
          Select a conversation to view prospect details and shared media.
        </div>
      );
    }
    const lead = activeConversation.lead;
    const consentStatus = activeConversation.whatsappConsentStatus || 'UNKNOWN';

    return (
      <div className="flex flex-col h-full">
        {/* Sub-tabs: Details vs Media */}
        <div className="px-3 pt-2.5 pb-2 border-b flex items-center gap-1.5 bg-muted/20">
          <button
            type="button"
            onClick={() => setProfileTab('details')}
            className={`flex-1 py-1.5 rounded-md text-xs font-semibold transition ${
              profileTab === 'details'
                ? 'bg-background shadow-sm text-foreground'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            Contact Details
          </button>
          <button
            type="button"
            onClick={() => setProfileTab('media')}
            className={`flex-1 py-1.5 rounded-md text-xs font-semibold transition ${
              profileTab === 'media'
                ? 'bg-background shadow-sm text-foreground'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            Media ({sharedMediaItems.length})
          </button>
        </div>

        {profileTab === 'media' ? (
          <div className="flex-1 overflow-y-auto p-3 space-y-2.5 text-xs">
            {sharedMediaItems.length === 0 ? (
              <div className="text-center text-muted-foreground py-10">
                No photos, voice notes, or documents shared yet.
              </div>
            ) : (
              sharedMediaItems.map((m: any) => (
                <div key={m.id} className="p-2 rounded-lg border bg-muted/20 space-y-1.5">
                  <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                    <span className="uppercase font-semibold">{m.messageType || 'Attachment'}</span>
                    <span>{formatDate(m.createdAt || m.receivedAt || m.sentAt)}</span>
                  </div>
                  {m.mediaUrl && (m.messageType === 'image' || m.mediaMimeType?.startsWith('image/')) && (
                    <AuthMediaImage
                      src={m.mediaUrl}
                      alt={m.mediaFilename || 'Photo'}
                      onClick={(resolved) => setLightboxImageUrl(resolved)}
                    />
                  )}
                  {m.mediaUrl && (m.messageType === 'voice' || m.messageType === 'audio') && (
                    <WhatsAppVoicePlayer src={m.mediaUrl} isOutgoing={m.isOutgoing} />
                  )}
                  {m.mediaUrl && m.messageType === 'document' && (
                    <AuthMediaDocument
                      src={m.mediaUrl}
                      filename={m.mediaFilename || 'Document'}
                      isOutgoing={m.isOutgoing}
                    />
                  )}
                  {m.attachments?.map((att: any, idx: number) => (
                    <a
                      key={idx}
                      href={att.url || att.path}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center justify-between px-2.5 py-1.5 rounded border bg-background text-[11px] hover:bg-muted"
                    >
                      <span className="truncate max-w-[180px]">{att.filename || 'File'}</span>
                      <Download className="h-3.5 w-3.5 shrink-0" />
                    </a>
                  ))}
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="flex-1 overflow-y-auto p-3.5 space-y-4 text-xs">
            {/* Lead Header + Score */}
            <div className="flex items-start justify-between gap-2 border-b pb-3">
              <div className="min-w-0">
                <div className="font-bold text-sm truncate">{getLeadDisplayName(lead)}</div>
                <div className="text-[11px] text-muted-foreground truncate">
                  {lead.category || 'Business Lead'}
                </div>
              </div>
              {lead.leadScore !== null && lead.leadScore !== undefined && (
                <div className="text-right shrink-0">
                  <div className="font-black text-sm text-emerald-600">{lead.leadScore}/100</div>
                  {lead.priority && <StatusBadge status={lead.priority} />}
                </div>
              )}
            </div>

            {/* Key Info */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-muted-foreground flex items-center shrink-0">
                  <MapPin className="h-3.5 w-3.5 mr-1.5" /> Location
                </span>
                <span className="text-right truncate">
                  {[lead.city, lead.country].filter(Boolean).join(', ') || 'N/A'}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-muted-foreground flex items-center shrink-0">
                  <Globe className="h-3.5 w-3.5 mr-1.5" /> Website
                </span>
                {lead.website ? (
                  <a
                    href={lead.website}
                    target="_blank"
                    rel="noreferrer"
                    className="text-primary underline truncate max-w-[155px]"
                  >
                    {lead.website.replace(/^https?:\/\//, '')}
                  </a>
                ) : (
                  <span className="text-muted-foreground">None</span>
                )}
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-muted-foreground flex items-center shrink-0">
                  <Mail className="h-3.5 w-3.5 mr-1.5" /> Contact
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(lead.whatsappNumber || lead.email || '');
                    setCopiedContact(true);
                    setTimeout(() => setCopiedContact(false), 1500);
                  }}
                  className="font-mono text-[11px] flex items-center hover:text-primary truncate"
                >
                  <span className="truncate max-w-[140px]">
                    {lead.whatsappNumber || lead.email || 'N/A'}
                  </span>
                  {copiedContact ? (
                    <Check className="h-3 w-3 ml-1 text-emerald-600 shrink-0" />
                  ) : (
                    <Copy className="h-3 w-3 ml-1 shrink-0" />
                  )}
                </button>
              </div>
            </div>

            {/* Sales Stage */}
            <div className="border-t pt-3 space-y-1.5">
              <label className="font-semibold text-muted-foreground flex items-center">
                <Target className="h-3.5 w-3.5 mr-1.5" /> Pipeline Stage
              </label>
              <select
                value={lead.crmStatus || 'IMPORTED'}
                onChange={(e) =>
                  updateLeadMutation.mutate({
                    leadId: lead.id,
                    payload: { crmStatus: e.target.value },
                  })
                }
                className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs"
              >
                <option value="IMPORTED">Discovered</option>
                <option value="RESEARCHED">Researched</option>
                <option value="QUALIFIED">Qualified</option>
                <option value="CONTACTED">Contacted</option>
                <option value="REPLIED">Replied</option>
                <option value="INTERESTED">Interested</option>
                <option value="NEGOTIATION">Negotiation</option>
                <option value="MEETING_REQUESTED">Meeting Set</option>
                <option value="PROPOSAL_SENT">Proposal Sent</option>
                <option value="WON">Won</option>
                <option value="LOST">Lost</option>
              </select>
            </div>

            {/* WhatsApp Opt-In Consent Control */}
            {isWhatsApp && (
              <div className="border-t pt-3 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-muted-foreground flex items-center">
                    <ShieldCheck className="h-3.5 w-3.5 mr-1.5" /> WhatsApp Consent
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                      consentStatus === 'GRANTED'
                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                        : consentStatus === 'REVOKED'
                        ? 'bg-red-500/15 text-red-600'
                        : 'bg-muted text-muted-foreground'
                    }`}
                  >
                    {consentStatus}
                  </span>
                </div>
                {consentStatus !== 'GRANTED' && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={updateConsentMutation.isPending}
                    onClick={() =>
                      updateConsentMutation.mutate({
                        leadId: lead.id,
                        consentStatus: 'GRANTED',
                      })
                    }
                    className="w-full h-7 text-[11px]"
                  >
                    Mark Opt-In Granted (Templates)
                  </Button>
                )}
              </div>
            )}

            {/* Opportunities Detected */}
            {lead.researchSummary?.opportunitiesDetected?.length > 0 && (
              <div className="border-t pt-3 space-y-1.5">
                <div className="font-semibold text-muted-foreground">Digital Gaps Found</div>
                <ul className="list-disc pl-4 space-y-1 text-[11px] text-foreground">
                  {lead.researchSummary.opportunitiesDetected.slice(0, 4).map((o: string, idx: number) => (
                    <li key={idx}>{o}</li>
                  ))}
                </ul>
              </div>
            )}

            {/* Editable Notes */}
            <div className="border-t pt-3 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-muted-foreground">Sales Notes</span>
                {notesSavedToast && (
                  <span className="text-[10px] font-semibold text-emerald-600">Saved ✓</span>
                )}
              </div>
              <Textarea
                value={notesDraft}
                onChange={(e) => setNotesDraft(e.target.value)}
                placeholder="Add pricing agreements, requirements, or call follow-up notes..."
                className="min-h-[72px] text-[11px]"
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={updateLeadMutation.isPending}
                onClick={() =>
                  updateLeadMutation.mutate({
                    leadId: lead.id,
                    payload: { notes: notesDraft },
                  })
                }
                className="w-full h-7 text-[11px]"
              >
                <Save className="h-3 w-3 mr-1" /> Save Notes
              </Button>
            </div>

            <div className="border-t pt-3">
              <Button
                variant="destructive"
                size="sm"
                onClick={() => {
                  if (confirm('Suppress and opt out this contact?')) {
                    suppressLeadMutation.mutate(lead.id);
                  }
                }}
                className="w-full h-8 text-xs"
              >
                <ShieldBan className="h-3.5 w-3.5 mr-1.5" /> Opt Out / Suppress
              </Button>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="flex flex-1 h-full min-h-0 overflow-hidden bg-card sm:rounded-xl sm:border border-border/80 relative">
      {/* ══ PANE 1: CONVERSATION SIDEBAR ══════════════════════════════════ */}
      <aside
        className={`flex flex-col h-full min-h-0 border-r border-border/70 bg-card ${
          selectedConversationId
            ? 'hidden lg:flex lg:w-[305px] xl:w-[335px] shrink-0'
            : 'flex w-full lg:w-[305px] xl:w-[335px] shrink-0'
        }`}
      >
        {/* Clean Sidebar Top Header */}
        <div className="px-3.5 py-2.5 border-b bg-muted/20 space-y-2.5 shrink-0">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <h1 className="text-base font-bold tracking-tight text-foreground truncate">Chats & Inbox</h1>
              {totalUnreadCount > 0 && (
                <span className="h-5 min-w-5 px-1.5 rounded-full bg-emerald-600 text-white text-[10px] font-bold flex items-center justify-center shrink-0">
                  {totalUnreadCount}
                </span>
              )}
            </div>

            <div className="flex items-center gap-1.5 relative">
              <button
                type="button"
                onClick={() => toggleGlobalAiMutation.mutate(!globalAiAutoReply)}
                disabled={toggleGlobalAiMutation.isPending}
                className={`h-7 px-2 rounded-full border text-[10px] font-bold flex items-center gap-1 transition ${
                  globalAiAutoReply
                    ? 'bg-emerald-600/15 border-emerald-600/40 text-emerald-700 dark:text-emerald-300'
                    : 'bg-amber-500/15 border-amber-500/40 text-amber-700 dark:text-amber-300'
                }`}
                title="Toggle AI Auto-Reply globally"
              >
                <Bot className="h-3 w-3" />
                <span>AI {globalAiAutoReply ? 'ON' : 'OFF'}</span>
              </button>

              <button
                type="button"
                onClick={() => refetch()}
                disabled={isFetching}
                className="h-7 w-7 rounded-lg border bg-background flex items-center justify-center text-muted-foreground hover:text-foreground"
                title="Refresh"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
              </button>

              <div className="relative">
                <button
                  type="button"
                  onClick={() => setShowNewMenu((s) => !s)}
                  className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold flex items-center gap-1"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>New</span>
                </button>
                {showNewMenu && (
                  <div className="absolute right-0 mt-1.5 w-44 rounded-lg border bg-card shadow-xl p-1 z-30 text-xs">
                    <button
                      type="button"
                      onClick={() => {
                        setShowNewMenu(false);
                        setIsStartWaOpen(true);
                      }}
                      className="w-full flex items-center gap-2 px-2.5 py-2 rounded hover:bg-muted text-left"
                    >
                      <MessageSquare className="h-3.5 w-3.5 text-emerald-600" />
                      <span>New WhatsApp Chat</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setShowNewMenu(false);
                        setIsComposeOpen(true);
                      }}
                      className="w-full flex items-center gap-2 px-2.5 py-2 rounded hover:bg-muted text-left"
                    >
                      <Mail className="h-3.5 w-3.5 text-blue-600" />
                      <span>Compose Email</span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Channel Segmented Tabs */}
          <div className="grid grid-cols-3 rounded-lg bg-muted p-0.5 text-[11px]">
            {(['ALL', 'WHATSAPP', 'EMAIL'] as const).map((ch) => (
              <button
                key={ch}
                type="button"
                onClick={() => setChannelFilter(ch)}
                className={`py-1 rounded-md font-semibold transition ${
                  channelFilter === ch
                    ? 'bg-background text-foreground shadow-sm'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {ch === 'ALL' ? 'All' : ch === 'WHATSAPP' ? 'WhatsApp' : 'Email'}
              </button>
            ))}
          </div>

          {/* Search Input */}
          <div className="relative">
            <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              ref={searchInputRef}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search name, phone, email... (Ctrl+K)"
              className="pl-8 pr-7 h-8 text-xs rounded-lg bg-background"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                className="absolute right-2 top-2 text-muted-foreground hover:text-foreground"
                aria-label="Clear search"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* View Filter Chips */}
          <div className="flex items-center gap-1 overflow-x-auto pb-0.5 text-[10px]">
            {VIEW_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setViewFilter(tab.id)}
                className={`px-2.5 py-0.5 rounded-full font-semibold whitespace-nowrap transition ${
                  viewFilter === tab.id
                    ? 'bg-emerald-600 text-white'
                    : 'bg-muted text-muted-foreground hover:bg-muted/80'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {/* Scrollable Conversation Rows */}
        <div className="flex-1 overflow-y-auto divide-y divide-border/40">
          {isListLoading ? (
            <LoadingState message="Loading conversations..." />
          ) : filteredConversations.length === 0 ? (
            <EmptyState
              icon={MessageSquare}
              title="No conversations"
              description="Click '+ New' to start a WhatsApp chat or email."
            />
          ) : (
            filteredConversations.map((c: any) => {
              const isSelected = selectedConversationId === c.id;
              const displayName = getLeadDisplayName(c.lead);
              const lm = c.lastMessage;
              const cleanPreview = stripHtmlClientFallback(lm?.textBody || c.subject);

              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setSelectedConversationId(c.id)}
                  className={`w-full text-left px-3.5 py-2.5 text-xs transition hover:bg-muted/50 flex items-center gap-3 ${
                    isSelected ? 'bg-emerald-600/10 dark:bg-emerald-500/15' : ''
                  }`}
                >
                  <div className="relative shrink-0">
                    <div className="w-10 h-10 rounded-full bg-emerald-600/15 text-emerald-700 dark:text-emerald-300 font-bold text-xs flex items-center justify-center">
                      {getInitials(displayName)}
                    </div>
                    <span
                      className={`absolute -bottom-0.5 -right-0.5 w-3.5 h-3.5 rounded-full border-2 border-card ${
                        c.channel === 'WHATSAPP' ? 'bg-emerald-500' : 'bg-blue-500'
                      }`}
                      title={c.channel}
                    />
                  </div>

                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="font-semibold text-[13px] truncate text-foreground">
                        {displayName}
                      </span>
                      <span
                        className={`text-[10px] shrink-0 ${
                          c.unreadCount > 0 ? 'text-emerald-600 font-bold' : 'text-muted-foreground'
                        }`}
                      >
                        {formatBubbleTime(c.lastMessageAt) || formatDate(c.lastMessageAt)}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-1.5 mt-0.5">
                      <div className="flex items-center gap-1 min-w-0 text-[11px] text-muted-foreground truncate">
                        {lm?.isOutgoing && c.channel === 'WHATSAPP' && (
                          lm.status === 'read' ? (
                            <CheckCheck className="h-3.5 w-3.5 text-sky-500 shrink-0" />
                          ) : lm.status === 'delivered' ? (
                            <CheckCheck className="h-3.5 w-3.5 shrink-0" />
                          ) : (
                            <Check className="h-3.5 w-3.5 shrink-0" />
                          )
                        )}
                        <span className="truncate">
                          {lm?.messageType === 'voice'
                            ? '🎤 Voice note'
                            : lm?.messageType === 'image'
                            ? '📷 Photo'
                            : cleanPreview}
                        </span>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        <span
                          className={`text-[9px] px-1.5 py-0.2 rounded font-semibold ${
                            c.assignedTo === 'AI'
                              ? 'bg-purple-500/15 text-purple-600 dark:text-purple-300'
                              : 'bg-muted text-muted-foreground'
                          }`}
                        >
                          {c.assignedTo}
                        </span>
                        {c.unreadCount > 0 && (
                          <span className="h-4 min-w-4 px-1 rounded-full bg-emerald-600 text-white text-[10px] font-bold flex items-center justify-center">
                            {c.unreadCount}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* ══ PANE 2: MAIN CHAT / EMAIL STREAM ═══════════════════════════════ */}
      <section
        className={`flex-col flex-1 min-w-0 h-full min-h-0 relative ${
          selectedConversationId ? 'flex' : 'hidden lg:flex'
        }`}
        onDragOver={(e) => {
          if (!isWhatsApp || !activeConversation) return;
          e.preventDefault();
          setIsDraggingFile(true);
        }}
        onDragLeave={(e) => {
          if (e.currentTarget === e.target) setIsDraggingFile(false);
        }}
        onDrop={(e) => {
          if (!isWhatsApp || !activeConversation) return;
          e.preventDefault();
          setIsDraggingFile(false);
          const dropped = e.dataTransfer.files?.[0];
          if (dropped) stageFileForPreview(dropped);
        }}
      >
        {isDraggingFile && (
          <div className="absolute inset-0 z-30 bg-emerald-600/20 backdrop-blur-sm border-2 border-dashed border-emerald-500 flex flex-col items-center justify-center text-emerald-900 dark:text-emerald-100 pointer-events-none">
            <ImageIcon className="h-10 w-10 mb-2" />
            <p className="font-bold text-sm">Drop photo, video, audio or document to send</p>
          </div>
        )}

        {!selectedConversationId ? (
          <div className="flex h-full items-center justify-center p-8 bg-[#efeae2]/60 dark:bg-[#0b141a]">
            <EmptyState
              icon={MessageSquare}
              title="Shaliach Unified Inbox"
              description="Select a WhatsApp or Email thread on the left to start chatting, drop screenshots, record voice notes, or review AI replies."
            />
          </div>
        ) : isThreadLoading ? (
          <LoadingState message="Loading conversation..." />
        ) : (
          <div className="flex flex-col h-full min-h-0">
            {/* Compact Single-Row Chat Header */}
            <header className="px-3 sm:px-4 py-2.5 border-b bg-card flex items-center justify-between gap-2 shrink-0 z-10">
              <div className="flex items-center gap-2 min-w-0">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelectedConversationId(null)}
                  className="lg:hidden h-8 w-8 p-0 shrink-0"
                  aria-label="Back to chats"
                >
                  <ArrowLeft className="h-4 w-4" />
                </Button>

                <button
                  type="button"
                  onClick={() => {
                    if (typeof window !== 'undefined' && window.innerWidth < 1280) {
                      setMobileProfileOpen(true);
                    } else {
                      setShowDesktopProfile((p) => !p);
                    }
                  }}
                  className="flex items-center gap-2.5 min-w-0 text-left hover:opacity-85 transition"
                >
                  <div className="w-9 h-9 rounded-full bg-emerald-600/15 text-emerald-700 dark:text-emerald-300 font-bold text-xs flex items-center justify-center shrink-0">
                    {getInitials(getLeadDisplayName(activeConversation?.lead))}
                  </div>
                  <div className="min-w-0">
                    <div className="font-bold text-sm truncate leading-tight">
                      {getLeadDisplayName(activeConversation?.lead)}
                    </div>
                    <div className="text-[11px] text-muted-foreground flex items-center gap-1.5 truncate">
                      <span className="truncate">
                        {activeConversation?.lead?.whatsappNumber ||
                          activeConversation?.lead?.email ||
                          activeConversation?.channel}
                      </span>
                      {isWhatsApp && (
                        <span
                          className={`hidden sm:inline font-semibold ${
                            activeConversation?.within24hWindow ? 'text-emerald-600' : 'text-amber-600'
                          }`}
                        >
                          · {activeConversation?.within24hWindow ? '24h Open' : 'Template Only'}
                        </span>
                      )}
                    </div>
                  </div>
                </button>
              </div>

              <div className="flex items-center gap-1 sm:gap-1.5 shrink-0">
                <Button
                  size="sm"
                  variant={activeConversation?.assignedTo === 'HUMAN' ? 'default' : 'outline'}
                  onClick={() =>
                    toggleAssignmentMutation.mutate(
                      activeConversation?.assignedTo === 'HUMAN'
                        ? { assignedTo: 'AI', aiEnabled: true, reason: null }
                        : { assignedTo: 'HUMAN', aiEnabled: false, reason: 'Operator manual takeover' }
                    )
                  }
                  className="h-8 px-2 sm:px-2.5 text-[11px]"
                >
                  {activeConversation?.assignedTo === 'HUMAN' ? (
                    <>
                      <UserCheck className="h-3.5 w-3.5 sm:mr-1" />
                      <span className="hidden sm:inline">Human Mode</span>
                    </>
                  ) : (
                    <>
                      <Bot className="h-3.5 w-3.5 sm:mr-1 text-purple-500" />
                      <span className="hidden sm:inline">AI Active</span>
                    </>
                  )}
                </Button>

                <Button
                  size="sm"
                  variant={showThreadSearch ? 'secondary' : 'ghost'}
                  onClick={() => {
                    setShowThreadSearch((s) => !s);
                    setThreadSearchQuery('');
                  }}
                  className="h-8 w-8 p-0"
                  title="Search inside chat"
                >
                  <Search className="h-4 w-4" />
                </Button>

                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => router.push('/calls')}
                  className="hidden sm:inline-flex h-8 w-8 p-0"
                  title="Calls Console"
                >
                  <PhoneCall className="h-4 w-4" />
                </Button>

                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    if (typeof window !== 'undefined' && window.innerWidth < 1280) {
                      setMobileProfileOpen(true);
                    } else {
                      setShowDesktopProfile((p) => !p);
                    }
                  }}
                  className="h-8 w-8 p-0"
                  title="Contact details & shared media"
                >
                  <Info className="h-4 w-4" />
                </Button>

                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    if (confirm('Delete this conversation thread?')) {
                      deleteConversationMutation.mutate(activeConversation.id);
                    }
                  }}
                  className="h-8 w-8 p-0 text-muted-foreground hover:text-destructive"
                  title="Delete thread"
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            </header>

            {/* In-chat Search Bar */}
            {showThreadSearch && (
              <div className="px-3 py-2 border-b bg-muted/30 flex items-center gap-2 shrink-0">
                <Search className="h-3.5 w-3.5 text-muted-foreground" />
                <Input
                  autoFocus
                  value={threadSearchQuery}
                  onChange={(e) => setThreadSearchQuery(e.target.value)}
                  placeholder="Filter messages in this thread..."
                  className="h-7 text-xs bg-background flex-1"
                />
                <button
                  type="button"
                  onClick={() => {
                    setShowThreadSearch(false);
                    setThreadSearchQuery('');
                  }}
                  className="p-1 text-muted-foreground hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {/* Slim Conditional Banners */}
            {isWhatsApp && activeConversation?.assignedTo === 'AI' && !globalAiAutoReply && (
              <div className="px-3.5 py-1.5 bg-amber-500/15 border-b border-amber-500/30 text-[11px] flex items-center justify-between gap-2 text-amber-900 dark:text-amber-200 shrink-0">
                <span className="truncate">
                  <strong>AI Auto-Reply is OFF</strong> — replies wait for your approval.
                </span>
                <button
                  type="button"
                  onClick={() => toggleGlobalAiMutation.mutate(true)}
                  className="px-2 py-0.5 rounded bg-amber-600 text-white font-semibold hover:bg-amber-700 shrink-0"
                >
                  Turn AI ON
                </button>
              </div>
            )}

            {isWhatsApp && !activeConversation?.within24hWindow && (
              <div className="px-3.5 py-1.5 bg-blue-500/10 border-b border-blue-500/20 text-[11px] flex items-center justify-between gap-2 text-blue-900 dark:text-blue-200 shrink-0">
                <span className="truncate">24h window closed — use an approved template to message first.</span>
                <button
                  type="button"
                  onClick={() => setIsTemplateModalOpen(true)}
                  className="px-2 py-0.5 rounded bg-blue-600 text-white font-semibold hover:bg-blue-700 shrink-0"
                >
                  Send Template
                </button>
              </div>
            )}

            {/* Message Stream */}
            <div
              ref={messagesScrollRef}
              onScroll={(e) => {
                const el = e.currentTarget;
                setShowScrollBottom(el.scrollHeight - el.scrollTop - el.clientHeight > 160);
              }}
              className={`flex-1 overflow-y-auto px-3 sm:px-5 py-3 space-y-2.5 ${
                isWhatsApp ? 'bg-[#efeae2] dark:bg-[#0b141a]' : 'bg-muted/20'
              }`}
              style={
                isWhatsApp
                  ? {
                      backgroundImage: 'radial-gradient(rgba(128,128,128,0.09) 1px, transparent 1px)',
                      backgroundSize: '18px 18px',
                    }
                  : undefined
              }
            >
              {visibleTimeline.map((m: any, idx: number) => {
                const prev = visibleTimeline[idx - 1];
                const curDate = formatDateDivider(m.timestamp);
                const prevDate = prev ? formatDateDivider(prev.timestamp) : null;
                const showDivider = curDate !== prevDate;

                // ── CLEAN STRUCTURED EMAIL CARD ─────────────────────────
                if (m.sourceChannel === 'EMAIL') {
                  const cleanText = stripHtmlClientFallback(m.textBody || m.htmlBody);
                  const hasHtml = Boolean(m.htmlBody && /<[a-z][\s\S]*>/i.test(m.htmlBody));
                  return (
                    <React.Fragment key={`EMAIL-${m.id}`}>
                      {showDivider && (
                        <div className="flex justify-center my-2">
                          <span className="px-3 py-0.5 rounded-full bg-card border text-[10px] font-medium text-muted-foreground shadow-sm">
                            {curDate}
                          </span>
                        </div>
                      )}
                      <div
                        className={`rounded-xl border bg-card p-3.5 shadow-sm space-y-2 text-[13px] max-w-3xl ${
                          m.isOutgoing
                            ? 'ml-auto border-emerald-500/30 bg-emerald-500/5'
                            : 'mr-auto border-border'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
                          <div className="min-w-0">
                            <div className="font-bold text-xs text-foreground truncate">
                              {m.subject || '(No Subject)'}
                            </div>
                            <div className="text-[11px] text-muted-foreground truncate">
                              {m.isOutgoing
                                ? `From: ${m.fromEmail || 'Joshua Caleb'} → To: ${m.toEmail || ''}`
                                : `From: ${m.fromName ? `${m.fromName} <${m.fromEmail}>` : m.fromEmail}`}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground shrink-0">
                            {m.classification && <StatusBadge status={m.classification} />}
                            <span>{formatBubbleTime(m.sentAt || m.receivedAt || m.createdAt)}</span>
                          </div>
                        </div>

                        {cleanText && (
                          <div className="whitespace-pre-line leading-relaxed text-foreground break-words text-[13px]">
                            {cleanText}
                          </div>
                        )}

                        {hasHtml && (
                          <div>
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedHtmlEmails((p) => ({ ...p, [m.id]: !p[m.id] }))
                              }
                              className="text-[11px] text-primary hover:underline font-medium"
                            >
                              {expandedHtmlEmails[m.id] ? 'Hide formatted email' : 'View formatted HTML email'}
                            </button>
                            {expandedHtmlEmails[m.id] && (
                              <iframe
                                title={`email-${m.id}`}
                                sandbox=""
                                srcDoc={m.htmlBody}
                                className="mt-2 w-full h-64 rounded-lg border bg-white"
                              />
                            )}
                          </div>
                        )}

                        {m.attachments?.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {m.attachments.map((att: any, ai: number) => (
                              <a
                                key={ai}
                                href={att.url || att.path}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border bg-muted/40 text-xs hover:bg-muted"
                              >
                                <FileText className="h-3.5 w-3.5 text-blue-600" />
                                <span className="truncate max-w-[160px]">{att.filename || 'Attachment'}</span>
                                <Download className="h-3 w-3" />
                              </a>
                            ))}
                          </div>
                        )}

                        {m.quotedText && (
                          <div>
                            <button
                              type="button"
                              onClick={() => setExpandedQuotes((p) => ({ ...p, [m.id]: !p[m.id] }))}
                              className="text-[11px] text-muted-foreground hover:underline"
                            >
                              {expandedQuotes[m.id] ? 'Hide previous thread' : 'Show previous thread'}
                            </button>
                            {expandedQuotes[m.id] && (
                              <div className="mt-1.5 p-2.5 rounded-lg bg-muted/50 text-[11px] whitespace-pre-line text-muted-foreground">
                                {stripHtmlClientFallback(m.quotedText)}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </React.Fragment>
                  );
                }

                // ── WHATSAPP CHAT BUBBLE ─────────────────────────────────
                const quotedOrigin = m.replyToWaMessageId ? timelineByWaId[m.replyToWaMessageId] : null;
                const sharedLoc = m.interactivePayload?.location;
                const sharedContacts = m.interactivePayload?.contacts;
                const reactionBadge = m.interactivePayload?.reaction || m.interactivePayload?.operatorReaction;

                const bubbleColors = m.isOutgoing
                  ? 'ml-auto bg-[#d9fdd3] text-[#111b21] dark:bg-[#005c4b] dark:text-[#e9edef] rounded-2xl rounded-tr-sm'
                  : 'mr-auto bg-white text-[#111b21] dark:bg-[#202c33] dark:text-[#e9edef] rounded-2xl rounded-tl-sm';

                return (
                  <React.Fragment key={`WA-${m.id}`}>
                    {showDivider && (
                      <div className="flex justify-center my-2">
                        <span className="px-3 py-0.5 rounded-lg bg-white/85 dark:bg-[#182229] text-[10px] font-medium text-muted-foreground shadow-sm">
                          {curDate}
                        </span>
                      </div>
                    )}

                    <div
                      className={`group relative max-w-[88%] sm:max-w-[74%] px-3 py-2 text-[13px] shadow-sm space-y-1 ${bubbleColors} ${
                        reactionBadge ? 'mb-3' : ''
                      }`}
                    >
                      {(m.sentBy === 'AI' || m.sentBy === 'MOBILE_APP') && (
                        <div className="flex items-center justify-between gap-2 text-[10px] font-semibold opacity-75">
                          <span>{m.sentBy === 'AI' ? '🤖 Shaliach AI' : '📱 Phone App'}</span>
                          {m.classification && (
                            <span className="px-1.5 rounded bg-black/5 dark:bg-white/10 text-[9px]">
                              {m.classification}
                            </span>
                          )}
                        </div>
                      )}

                      {/* Hover Reply & Emoji React Bar */}
                      {m.waMessageId && (
                        <div className="opacity-0 group-hover:opacity-100 transition absolute -top-3 right-2 flex items-center gap-0.5 rounded-full bg-card border shadow-md px-1 py-0.5 z-10 text-foreground">
                          <button
                            type="button"
                            onClick={() => setReplyingToMsg(m)}
                            className="p-1 rounded-full hover:bg-muted"
                            title="Reply"
                          >
                            <Reply className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setReactingMessageId((cur) => (cur === m.waMessageId ? null : m.waMessageId))
                            }
                            className="p-1 rounded-full hover:bg-muted"
                            title="React"
                          >
                            <Smile className="h-3 w-3" />
                          </button>
                        </div>
                      )}

                      {reactingMessageId === m.waMessageId && (
                        <div className="flex items-center gap-1 p-1 rounded-full bg-card border shadow-lg w-fit">
                          {REACTION_EMOJIS.map((em) => (
                            <button
                              key={em}
                              type="button"
                              onClick={() =>
                                sendReactionMutation.mutate({
                                  conversationId: activeConversation.id,
                                  targetWaMessageId: m.waMessageId,
                                  emoji: em,
                                })
                              }
                              className="text-base hover:scale-125 transition px-1"
                            >
                              {em}
                            </button>
                          ))}
                        </div>
                      )}

                      {/* Quoted Reply Preview */}
                      {m.replyToWaMessageId && (
                        <div className="px-2.5 py-1.5 rounded-lg border-l-4 border-emerald-600 bg-black/5 dark:bg-black/25 text-[11px]">
                          <div className="font-semibold text-emerald-700 dark:text-emerald-300 text-[10px]">
                            {quotedOrigin?.isOutgoing ? 'You' : activeConversation?.lead?.businessName || 'Customer'}
                          </div>
                          <div className="truncate opacity-80">
                            {quotedOrigin?.textBody || `[${quotedOrigin?.messageType || 'Referenced message'}]`}
                          </div>
                        </div>
                      )}

                      {/* Location Card */}
                      {sharedLoc && sharedLoc.latitude !== undefined && (
                        <a
                          href={`https://maps.google.com/?q=${sharedLoc.latitude},${sharedLoc.longitude}`}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center gap-2 p-2 rounded-lg bg-black/5 dark:bg-black/20 border border-black/10 hover:opacity-90"
                        >
                          <MapPin className="h-5 w-5 text-red-500 shrink-0" />
                          <div className="min-w-0 flex-1">
                            <div className="font-semibold text-xs truncate">
                              {sharedLoc.name || 'Shared Location'}
                            </div>
                            <div className="text-[10px] opacity-75 truncate">
                              {sharedLoc.address || `${sharedLoc.latitude}, ${sharedLoc.longitude}`}
                            </div>
                          </div>
                          <ExternalLink className="h-3.5 w-3.5 shrink-0 opacity-70" />
                        </a>
                      )}

                      {/* Shared Contact Card */}
                      {Array.isArray(sharedContacts) && sharedContacts.length > 0 && (
                        <div className="space-y-1">
                          {sharedContacts.map((sc: any, sci: number) => (
                            <div
                              key={sci}
                              className="flex items-center gap-2 p-2 rounded-lg bg-black/5 dark:bg-black/20 border border-black/10"
                            >
                              <User className="h-4 w-4 text-emerald-600 shrink-0" />
                              <div className="min-w-0">
                                <div className="font-semibold text-xs">{sc.name}</div>
                                <div className="text-[10px] font-mono opacity-80">
                                  {(sc.phones || []).join(', ')}
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Media */}
                      {m.mediaUrl && (m.messageType === 'image' || m.messageType === 'sticker' || m.mediaMimeType?.startsWith('image/')) && (
                        <AuthMediaImage
                          src={m.mediaUrl}
                          alt={m.mediaFilename || 'Image'}
                          onClick={(resolved) => setLightboxImageUrl(resolved)}
                        />
                      )}
                      {m.mediaUrl &&
                        (m.messageType === 'voice' ||
                          m.messageType === 'audio' ||
                          m.mediaMimeType?.startsWith('audio/')) && (
                          <WhatsAppVoicePlayer src={m.mediaUrl} isOutgoing={m.isOutgoing} />
                        )}
                      {m.mediaUrl && m.messageType === 'video' && <AuthMediaVideo src={m.mediaUrl} />}
                      {m.mediaUrl && m.messageType === 'document' && (
                        <AuthMediaDocument
                          src={m.mediaUrl}
                          filename={m.mediaFilename || 'Document'}
                          isOutgoing={m.isOutgoing}
                        />
                      )}

                      {/* Interactive Quick-Reply Buttons */}
                      {m.interactivePayload?.action?.buttons && (
                        <div className="pt-1 space-y-1">
                          {m.interactivePayload.action.buttons.map((b: any, bi: number) => (
                            <div
                              key={bi}
                              className="text-center py-1 px-2 rounded bg-black/5 dark:bg-white/10 text-[11px] font-medium text-emerald-700 dark:text-emerald-300"
                            >
                              ↩ {b?.reply?.title || b?.title}
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Text + Timestamp + Ticks */}
                      {!sharedLoc && !sharedContacts && (
                        <div className="flex flex-wrap items-end justify-between gap-2">
                          {m.textBody ? (
                            <p className="whitespace-pre-line leading-snug break-words flex-1 min-w-[50px]">
                              {m.textBody}
                            </p>
                          ) : (
                            <span />
                          )}

                          <span className="inline-flex items-center gap-1 text-[10px] opacity-65 ml-auto shrink-0 pt-1">
                            <span>{formatBubbleTime(m.sentAt || m.receivedAt || m.createdAt)}</span>
                            {m.isOutgoing && (
                              m.status === 'sending' ? (
                                <Clock className="h-3 w-3" />
                              ) : m.status === 'failed' ? (
                                <span title={m.errorMessage || 'Failed'}>
                                  <AlertCircle className="h-3.5 w-3.5 text-red-500" />
                                </span>
                              ) : m.status === 'read' ? (
                                <CheckCheck className="h-3.5 w-3.5 text-[#53bdeb]" />
                              ) : m.status === 'delivered' ? (
                                <CheckCheck className="h-3.5 w-3.5" />
                              ) : (
                                <Check className="h-3.5 w-3.5" />
                              )
                            )}
                          </span>
                        </div>
                      )}

                      {m.status === 'failed' && m.errorMessage && (
                        <div className="text-[10px] text-red-600 dark:text-red-400 font-medium">
                          Failed: {m.errorMessage}
                        </div>
                      )}

                      {reactionBadge && (
                        <span className="absolute -bottom-2.5 right-2 px-1.5 py-0.2 rounded-full bg-card border shadow-sm text-xs">
                          {reactionBadge}
                        </span>
                      )}
                    </div>
                  </React.Fragment>
                );
              })}
              <div ref={messagesEndRef} />
            </div>

            {showScrollBottom && (
              <button
                type="button"
                onClick={() => scrollToBottom(true)}
                className="absolute bottom-24 right-5 h-9 w-9 rounded-full bg-card border shadow-md flex items-center justify-center hover:bg-muted z-20"
                title="Jump to latest"
              >
                <ChevronDown className="h-4 w-4" />
              </button>
            )}

            {/* Clean Un-Clustered Composer */}
            <footer className="border-t bg-[#f0f2f5] dark:bg-[#202c33] px-2.5 sm:px-3.5 py-2 space-y-2 shrink-0 relative">
              {replyingToMsg && (
                <div className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-card border-l-4 border-emerald-600 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-emerald-600 text-[10px]">
                      Replying to {replyingToMsg.isOutgoing ? 'yourself' : getLeadDisplayName(activeConversation?.lead)}
                    </div>
                    <div className="truncate text-muted-foreground text-[11px]">
                      {replyingToMsg.textBody || `[${replyingToMsg.messageType}]`}
                    </div>
                  </div>
                  <button type="button" onClick={() => setReplyingToMsg(null)} className="p-1 hover:bg-muted rounded">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              {showEmojiPicker && (
                <div className="p-2 rounded-xl bg-card border shadow-lg flex flex-wrap gap-1.5 max-w-xs">
                  {QUICK_EMOJIS.map((em) => (
                    <button
                      key={em}
                      type="button"
                      onClick={() => setReplyBody((p) => p + em)}
                      className="text-lg hover:scale-125 transition p-0.5"
                    >
                      {em}
                    </button>
                  ))}
                </div>
              )}

              {showAttachMenu && (
                <div className="absolute bottom-16 left-3 w-56 rounded-xl border bg-card shadow-xl p-1.5 z-30 text-xs space-y-0.5">
                  {isWhatsApp && (
                    <>
                      <button
                        type="button"
                        onClick={() => mediaFileInputRef.current?.click()}
                        className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-muted text-left"
                      >
                        <Paperclip className="h-4 w-4 text-emerald-600" />
                        <span>Photo, Video or Document</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setShowAttachMenu(false);
                          setIsTemplateModalOpen(true);
                        }}
                        className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-muted text-left"
                      >
                        <LayoutTemplate className="h-4 w-4 text-blue-600" />
                        <span>Send Approved Template</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setShowAttachMenu(false);
                          setIsInteractiveOpen(true);
                        }}
                        className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-muted text-left"
                      >
                        <MousePointerClick className="h-4 w-4 text-purple-600" />
                        <span>Interactive Reply Buttons</span>
                      </button>
                      <div className="border-t my-1" />
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      setReplyBody((p) => `${p ? p + '\n\n' : ''}Portfolio: ${mainSiteUrl}`);
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-muted text-left"
                  >
                    <Briefcase className="h-4 w-4 text-amber-600" />
                    <span>Insert Portfolio Link</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      setReplyBody((p) => `${p ? p + '\n\n' : ''}https://www.loom.com/share/c8efd0866bcc42ddb4ab7db3a3cb0a09`);
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-muted text-left"
                  >
                    <Video className="h-4 w-4 text-rose-600" />
                    <span>Insert 60s Walkthrough</span>
                  </button>
                </div>
              )}

              {!isWhatsApp && (
                <Input
                  value={replySubject}
                  onChange={(e) => setReplySubject(e.target.value)}
                  placeholder="Email subject..."
                  className="h-8 text-xs font-semibold bg-card"
                />
              )}

              <input
                ref={mediaFileInputRef}
                type="file"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) stageFileForPreview(f);
                  e.target.value = '';
                }}
              />

              {isRecording ? (
                <div className="flex items-center justify-between gap-3 px-3 py-2 rounded-xl bg-card border border-red-500/40">
                  <button
                    type="button"
                    onClick={cancelVoiceRecording}
                    className="p-2 rounded-full text-red-500 hover:bg-red-500/10"
                    title="Discard"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>

                  <div className="flex items-center gap-2.5 flex-1">
                    <span className="h-2.5 w-2.5 rounded-full bg-red-500 animate-pulse" />
                    <span className="font-mono text-xs font-bold">{formatTimer(recordingSeconds)}</span>
                    <div className="flex-1 flex items-center gap-1 h-4 overflow-hidden">
                      {Array.from({ length: 16 }).map((_, i) => (
                        <span
                          key={i}
                          className="flex-1 rounded-full bg-emerald-500/60 animate-pulse"
                          style={{
                            height: `${35 + ((i * 23) % 65)}%`,
                            animationDelay: `${i * 70}ms`,
                          }}
                        />
                      ))}
                    </div>
                  </div>

                  <Button
                    type="button"
                    size="sm"
                    onClick={stopAndSendVoiceRecording}
                    className="h-9 px-3.5 rounded-full bg-emerald-600 hover:bg-emerald-700 text-white"
                  >
                    <Send className="h-4 w-4 mr-1" /> Send
                  </Button>
                </div>
              ) : (
                <div className="flex items-end gap-1.5 sm:gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu((s) => !s);
                      setShowEmojiPicker(false);
                    }}
                    className="h-10 w-9 rounded-full flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-black/5 dark:hover:bg-white/10 shrink-0"
                    title="Attach & tools"
                  >
                    <Plus className="h-5 w-5" />
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setShowEmojiPicker((s) => !s);
                      setShowAttachMenu(false);
                    }}
                    className="hidden sm:flex h-10 w-9 rounded-full items-center justify-center text-muted-foreground hover:text-foreground hover:bg-black/5 dark:hover:bg-white/10 shrink-0"
                    title="Emoji"
                  >
                    <Smile className="h-5 w-5" />
                  </button>

                  <button
                    type="button"
                    disabled={aiGenerateMutation.isPending}
                    onClick={() =>
                      aiGenerateMutation.mutate({
                        message: timeline[timeline.length - 1]?.textBody || 'Respond to this prospect',
                        channel: activeConversation.channel || 'EMAIL',
                        businessName: activeConversation.lead?.businessName || 'Prospect',
                        category: activeConversation.lead?.category || 'business',
                      })
                    }
                    className="h-10 px-2.5 rounded-full border bg-card flex items-center gap-1 text-[11px] font-semibold text-purple-600 hover:bg-muted shrink-0"
                    title="Draft reply with FixHubTech AI"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">
                      {aiGenerateMutation.isPending ? 'Drafting...' : 'AI Draft'}
                    </span>
                  </button>

                  <Textarea
                    ref={composerRef}
                    value={replyBody}
                    onChange={(e) => setReplyBody(e.target.value)}
                    onKeyDown={(e) => {
                      if (isWhatsApp && e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        handleSendUnifiedMessage();
                      }
                    }}
                    onPaste={(e) => {
                      if (!isWhatsApp) return;
                      const items = e.clipboardData?.items;
                      if (!items) return;
                      for (let i = 0; i < items.length; i++) {
                        if (items[i].type.startsWith('image/')) {
                          const f = items[i].getAsFile();
                          if (f) {
                            e.preventDefault();
                            stageFileForPreview(f);
                            break;
                          }
                        }
                      }
                    }}
                    placeholder={isWhatsApp ? 'Type a message...' : 'Write email reply...'}
                    className="min-h-[40px] max-h-[120px] text-[13px] flex-1 bg-card rounded-2xl resize-none py-2.5 px-3.5"
                    rows={1}
                  />

                  {isWhatsApp && !replyBody.trim() ? (
                    <Button
                      type="button"
                      onClick={startVoiceRecording}
                      className="h-10 w-10 p-0 rounded-full bg-emerald-600 hover:bg-emerald-700 text-white shrink-0"
                      title="Record voice note"
                    >
                      <Mic className="h-4 w-4" />
                    </Button>
                  ) : (
                    <Button
                      type="button"
                      onClick={handleSendUnifiedMessage}
                      disabled={!replyBody.trim() || sendEmailReplyMutation.isPending}
                      className="h-10 w-10 sm:w-auto sm:px-4 p-0 rounded-full bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shrink-0"
                    >
                      <Send className="h-4 w-4" />
                    </Button>
                  )}
                </div>
              )}
            </footer>
          </div>
        )}
      </section>

      {/* ══ PANE 3 (Desktop xl+): DOCKED CONTACT INTELLIGENCE PANEL ═══════ */}
      {showDesktopProfile && selectedConversationId && (
        <aside className="hidden xl:flex xl:w-[310px] shrink-0 flex-col h-full min-h-0 border-l border-border/70 bg-card">
          {renderContactProfileBody()}
        </aside>
      )}

      {/* ══ PANE 3 (Mobile/Tablet < xl): SLIDE-OVER CONTACT DRAWER ════════ */}
      {mobileProfileOpen && selectedConversationId && (
        <div className="fixed inset-0 z-50 xl:hidden flex justify-end">
          <div
            className="fixed inset-0 bg-black/50 backdrop-blur-sm"
            onClick={() => setMobileProfileOpen(false)}
          />
          <div className="relative z-10 w-full max-w-sm bg-card h-full shadow-2xl border-l flex flex-col">
            <div className="px-4 py-3 border-b flex items-center justify-between">
              <span className="font-bold text-sm">Contact & Lead Info</span>
              <button
                type="button"
                onClick={() => setMobileProfileOpen(false)}
                className="p-1.5 rounded-lg hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 min-h-0 overflow-hidden">{renderContactProfileBody()}</div>
          </div>
        </div>
      )}

      {/* Media Preview + Caption Modal */}
      <Dialog
        open={!!stagedMedia}
        onOpenChange={(open) => {
          if (!open && stagedMedia?.previewUrl) URL.revokeObjectURL(stagedMedia.previewUrl);
          if (!open) setStagedMedia(null);
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold">Send {stagedMedia?.mediaType?.toUpperCase()}</DialogTitle>
            <DialogDescription className="text-xs">
              Images are automatically compressed for instant WhatsApp delivery.
            </DialogDescription>
          </DialogHeader>
          {stagedMedia && (
            <div className="space-y-3 py-2 text-xs">
              {stagedMedia.mediaType === 'image' && stagedMedia.previewUrl && (
                <img
                  src={stagedMedia.previewUrl}
                  alt="Preview"
                  className="max-h-64 mx-auto rounded-lg object-contain border"
                />
              )}
              {stagedMedia.mediaType === 'video' && stagedMedia.previewUrl && (
                <video controls src={stagedMedia.previewUrl} className="max-h-64 w-full rounded-lg bg-black" />
              )}
              {(stagedMedia.mediaType === 'document' || stagedMedia.mediaType === 'audio') && (
                <div className="p-3 rounded-lg border bg-muted/40 flex items-center gap-2">
                  <FileText className="h-5 w-5 text-emerald-600" />
                  <div className="min-w-0">
                    <div className="font-semibold truncate">{stagedMedia.file.name}</div>
                    <div className="text-[10px] text-muted-foreground">
                      {(stagedMedia.file.size / 1024).toFixed(1)} KB
                    </div>
                  </div>
                </div>
              )}
              <Input
                value={stagedMedia.caption}
                onChange={(e) => setStagedMedia((s) => (s ? { ...s, caption: e.target.value } : null))}
                placeholder="Add a caption (optional)..."
                className="h-9 text-xs"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && stagedMedia) {
                    const current = stagedMedia;
                    setStagedMedia(null);
                    uploadMediaOptimistic(current.file, current.mediaType, current.caption.trim() || undefined);
                  }
                }}
              />
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setStagedMedia(null)}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="bg-emerald-600 hover:bg-emerald-700 text-white"
              onClick={() => {
                if (!stagedMedia) return;
                const current = stagedMedia;
                if (current.previewUrl) URL.revokeObjectURL(current.previewUrl);
                setStagedMedia(null);
                uploadMediaOptimistic(current.file, current.mediaType, current.caption.trim() || undefined);
              }}
            >
              <Send className="h-3.5 w-3.5 mr-1" /> Send Now
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Image Lightbox */}
      <Dialog open={!!lightboxImageUrl} onOpenChange={(o) => !o && setLightboxImageUrl(null)}>
        <DialogContent className="max-w-3xl p-2 bg-black/95 border-neutral-800">
          {lightboxImageUrl && (
            <div className="space-y-2">
              <img src={lightboxImageUrl} alt="Full preview" className="max-h-[80vh] mx-auto object-contain rounded" />
              <div className="flex justify-end px-2 pb-1">
                <a
                  href={lightboxImageUrl}
                  download="whatsapp-image"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-white/15 text-white text-xs hover:bg-white/25"
                >
                  <Download className="h-3.5 w-3.5" /> Download
                </a>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* New WhatsApp Chat Modal */}
      <Dialog open={isStartWaOpen} onOpenChange={setIsStartWaOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold flex items-center gap-2">
              <MessageSquare className="h-4 w-4 text-emerald-600" />
              Start New WhatsApp Chat
            </DialogTitle>
            <DialogDescription className="text-xs">
              Enter the prospect&apos;s international WhatsApp number (e.g. +2348012345678).
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2 text-xs">
            <div className="space-y-1">
              <label className="font-semibold">WhatsApp Number</label>
              <Input
                value={newWaPhone}
                onChange={(e) => setNewWaPhone(e.target.value)}
                placeholder="+234..."
                className="h-8 text-xs font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="font-semibold">Business / Contact Name (Optional)</label>
              <Input
                value={newWaName}
                onChange={(e) => setNewWaName(e.target.value)}
                placeholder="e.g. Nok Bistro"
                className="h-8 text-xs"
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsStartWaOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="bg-emerald-600 hover:bg-emerald-700 text-white"
              disabled={!newWaPhone.trim() || startWaChatMutation.isPending}
              onClick={() =>
                startWaChatMutation.mutate({
                  phoneNumber: newWaPhone.trim(),
                  businessName: newWaName.trim() || undefined,
                })
              }
            >
              Open Chat
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* WhatsApp Template Modal */}
      <Dialog open={isTemplateModalOpen} onOpenChange={setIsTemplateModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold">Send Approved WhatsApp Template</DialogTitle>
            <DialogDescription className="text-xs">
              Required when messaging outside the 24-hour customer service window (opt-in consent must be GRANTED).
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2 text-xs">
            <div className="space-y-1">
              <label className="font-semibold">Template Name</label>
              <Input value={tplName} onChange={(e) => setTplName(e.target.value)} list="meta-tpl-list" className="h-8 text-xs" />
              <datalist id="meta-tpl-list">
                {(waTemplates?.items || []).map((t: any) => (
                  <option key={t.id || t.name} value={t.name} />
                ))}
              </datalist>
            </div>
            <div className="space-y-1">
              <label className="font-semibold">Language Code</label>
              <Input value={tplLang} onChange={(e) => setTplLang(e.target.value)} className="h-8 text-xs" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsTemplateModalOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={!activeConversation?.lead?.id || sendWaTemplateMutation.isPending}
              onClick={() =>
                sendWaTemplateMutation.mutate({
                  leadId: activeConversation.lead.id,
                  conversationId: activeConversation.id,
                  templateName: tplName.trim(),
                  languageCode: tplLang.trim(),
                })
              }
            >
              Send Template
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Editable WhatsApp Interactive Buttons Modal */}
      <Dialog open={isInteractiveOpen} onOpenChange={setIsInteractiveOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold">Send Interactive Quick-Reply Buttons</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-2 text-xs">
            <Textarea
              value={interactiveBody}
              onChange={(e) => setInteractiveBody(e.target.value)}
              className="min-h-[76px] text-xs"
            />
            <div className="space-y-1.5">
              <label className="font-semibold text-muted-foreground">Quick-Reply Buttons (max 20 chars each)</label>
              {interactiveButtons.map((btn, idx) => (
                <Input
                  key={btn.id}
                  maxLength={20}
                  value={btn.title}
                  onChange={(e) =>
                    setInteractiveButtons((prev) =>
                      prev.map((b, i) => (i === idx ? { ...b, title: e.target.value } : b))
                    )
                  }
                  className="h-8 text-xs"
                />
              ))}
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsInteractiveOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="bg-emerald-600 hover:bg-emerald-700 text-white"
              disabled={!activeConversation?.id || sendInteractiveMutation.isPending}
              onClick={() =>
                sendInteractiveMutation.mutate({
                  conversationId: activeConversation.id,
                  bodyText: interactiveBody,
                  buttons: interactiveButtons.filter((b) => b.title.trim()),
                })
              }
            >
              Send Interactive Message
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Compose Direct Email Modal */}
      <Dialog open={isComposeOpen} onOpenChange={setIsComposeOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold flex items-center">
              <Mail className="h-5 w-5 mr-2 text-primary" />
              Compose Direct Email
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-2 text-xs">
            {senders && senders.length > 0 && (
              <div className="space-y-1">
                <label className="font-semibold">From Identity</label>
                <select
                  value={composeSenderId}
                  onChange={(e) => setComposeSenderId(e.target.value)}
                  className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs"
                >
                  {senders.map((s: any) => (
                    <option key={s.id} value={s.id}>
                      {s.fromName} &lt;{s.fromEmail}&gt;
                    </option>
                  ))}
                </select>
              </div>
            )}
            <Input
              type="email"
              value={composeTo}
              onChange={(e) => setComposeTo(e.target.value)}
              placeholder="prospect@business.com"
              className="h-8 text-xs font-mono"
            />
            <Input
              value={composeSubject}
              onChange={(e) => setComposeSubject(e.target.value)}
              placeholder="Subject"
              className="h-8 text-xs font-semibold"
            />
            <Textarea
              value={composeBody}
              onChange={(e) => setComposeBody(e.target.value)}
              placeholder="Hi, just curious — are you the owner of..."
              className="min-h-[120px] text-xs"
            />
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsComposeOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={composeMessageMutation.isPending || !composeTo.trim() || !composeSubject.trim() || !composeBody.trim()}
              onClick={() =>
                composeMessageMutation.mutate({
                  toEmail: composeTo.trim(),
                  subject: composeSubject.trim(),
                  bodyText: composeBody.trim(),
                  crmStatus: composeCrmStage,
                  senderProfileId: composeSenderId || undefined,
                })
              }
            >
              Send Message
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
