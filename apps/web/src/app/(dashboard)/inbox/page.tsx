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
  Badge,
  Card,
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
  Inbox,
  Send,
  Sparkles,
  Clock,
  Building,
  Mail,
  ShieldBan,
  Paperclip,
  Download,
  FileText,
  MessageSquare,
  ArrowLeft,
  Plus,
  Search,
  RefreshCw,
  Copy,
  Check,
  CheckCheck,
  Briefcase,
  DollarSign,
  Trash2,
  Video,
  Bot,
  UserCheck,
  PhoneCall,
  Mic,
  Square,
  Globe,
  MapPin,
  Target,
  LayoutTemplate,
  MousePointerClick,
} from 'lucide-react';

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

  if (lead.firstName && !isGeneric) {
    return `${lead.firstName} (${lead.businessName})`;
  }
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

const VIEW_TABS = [
  { id: 'ALL', label: 'All' },
  { id: 'UNREAD', label: 'Unread' },
  { id: 'AI', label: 'AI Active' },
  { id: 'HUMAN', label: 'Human' },
  { id: 'QUALIFIED', label: 'Qualified' },
  { id: 'FOLLOW_UPS', label: 'Follow-ups' },
  { id: 'CLOSED', label: 'Closed' },
];

export default function InboxPage() {
  const { user } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [viewFilter, setViewFilter] = useState('ALL');
  const [channelFilter, setChannelFilter] = useState<'ALL' | 'WHATSAPP' | 'EMAIL'>('ALL');
  const [searchQuery, setSearchQuery] = useState('');

  // Composer State
  const [replySubject, setReplySubject] = useState('');
  const [replyBody, setReplyBody] = useState('');
  const [targetCrmStage, setTargetCrmStage] = useState('INTERESTED');
  const [expandedQuotes, setExpandedQuotes] = useState<Record<string, boolean>>({});
  const [copiedContact, setCopiedContact] = useState(false);

  // Voice Note Recording State (WhatsApp Ogg/Opus or WebM)
  const [isRecording, setIsRecording] = useState(false);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const mediaFileInputRef = useRef<HTMLInputElement | null>(null);

  // Template & Interactive Modals
  const [isTemplateModalOpen, setIsTemplateModalOpen] = useState(false);
  const [tplName, setTplName] = useState('hello_world');
  const [tplLang, setTplLang] = useState('en_US');
  const [isInteractiveOpen, setIsInteractiveOpen] = useState(false);
  const [interactiveBody, setInteractiveBody] = useState('Would you like us to prepare a quick custom preview for your business?');

  // Compose Direct Email Modal State
  const [isComposeOpen, setIsComposeOpen] = useState(false);
  const [composeTo, setComposeTo] = useState('');
  const [composeSubject, setComposeSubject] = useState('');
  const [composeBody, setComposeBody] = useState('');
  const [composeCrmStage, setComposeCrmStage] = useState('CONTACTED');

  const mainSiteUrl = process.env.NEXT_PUBLIC_MAIN_SITE_URL || 'https://fixhubtech.com';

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

  // Real-time SSE updates
  useEffect(() => {
    if (!user || typeof window === 'undefined' || !('EventSource' in window)) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_URL.replace(/\/+$/, '')}/api/realtime/stream`, { withCredentials: true });
      es.onmessage = () => {
        queryClient.invalidateQueries({ queryKey: ['conversations'] });
        if (selectedConversationId) {
          queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
        }
      };
    } catch {}
    return () => {
      es?.close();
    };
  }, [user, selectedConversationId, queryClient]);

  const { data: conversationsData, isLoading: isListLoading, refetch, isFetching } = useQuery({
    queryKey: ['conversations', viewFilter, channelFilter],
    queryFn: () => apiFetch(`/api/inbox?view=${viewFilter}&channel=${channelFilter}&limit=50`),
    refetchInterval: 12000,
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
    if (activeConversation) {
      const latestInbound =
        activeConversation.inboundMessages?.[activeConversation.inboundMessages.length - 1];
      const draft =
        latestInbound?.draftReply ||
        (typeof latestInbound?.aiDraftReply === 'string' && latestInbound.aiDraftReply.startsWith('{')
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
    }
  }, [activeConversation?.id]);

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
    mutationFn: (body: any) =>
      apiFetch('/api/whatsapp/send/text', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      setReplyBody('');
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (err: any) => alert(`WhatsApp send failed: ${err.message}`),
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
    },
    onError: (err: any) => alert(`Interactive send failed: ${err.message}`),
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
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
  });

  const updateLeadStageMutation = useMutation({
    mutationFn: ({ leadId, status }: { leadId: string; status: string }) =>
      apiFetch(`/api/leads/${leadId}`, {
        method: 'PUT',
        body: JSON.stringify({ crmStatus: status }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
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
      sendWaTextMutation.mutate({
        conversationId: activeConversation.id,
        text: replyBody.trim(),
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

  const handleUploadWaMedia = async (file: File, forcedType?: string) => {
    if (!activeConversation) return;
    const inferredType =
      forcedType ||
      (file.type.startsWith('image/')
        ? 'image'
        : file.type.startsWith('video/')
        ? 'video'
        : file.type.startsWith('audio/')
        ? 'audio'
        : 'document');
    const fd = new FormData();
    fd.append('conversationId', activeConversation.id);
    fd.append('mediaType', inferredType);
    fd.append('file', file);
    try {
      await apiFetch('/api/whatsapp/send/media', { method: 'POST', body: fd });
      queryClient.invalidateQueries({ queryKey: ['conversation', selectedConversationId] });
    } catch (err: any) {
      alert(`Media upload failed: ${err.message}`);
    }
  };

  const toggleVoiceNoteRecording = async () => {
    if (isRecording) {
      mediaRecorderRef.current?.stop();
      setIsRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported('audio/ogg;codecs=opus') ? 'audio/ogg;codecs=opus' : 'audio/webm';
      const rec = new MediaRecorder(stream, { mimeType: mime });
      audioChunksRef.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(audioChunksRef.current, { type: mime });
        const ext = mime.includes('ogg') ? 'ogg' : 'webm';
        const file = new File([blob], `voice-note.${ext}`, { type: mime });
        await handleUploadWaMedia(file, 'voice');
      };
      mediaRecorderRef.current = rec;
      rec.start();
      setIsRecording(true);
    } catch (err: any) {
      alert(`Microphone access failed: ${err.message}`);
    }
  };

  const allConversations = conversationsData?.items || [];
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

  // Unified chronological timeline across WhatsApp and Email messages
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
    return [...waMsgs, ...outbox, ...inbox].sort((a, b) => a.timestamp - b.timestamp);
  }, [activeConversation]);

  const isWhatsApp = activeConversation?.channel === 'WHATSAPP';

  return (
    <div className="space-y-3">
      {/* Top Bar */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-foreground flex items-center">
            <Inbox className="h-5 w-5 sm:h-6 sm:w-6 mr-2 text-primary" />
            Unified Sales Inbox
          </h1>
          <p className="text-xs text-muted-foreground">
            WhatsApp Business + Email conversations, AI sales replies, voice notes, and lead research context.
          </p>
        </div>

        <div className="flex items-center space-x-2">
          <div className="flex rounded-lg border bg-card p-0.5 text-[11px]">
            {(['ALL', 'WHATSAPP', 'EMAIL'] as const).map((ch) => (
              <button
                key={ch}
                type="button"
                onClick={() => setChannelFilter(ch)}
                className={`px-2.5 py-1 rounded-md font-semibold transition ${
                  channelFilter === ch ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {ch === 'ALL' ? 'All Channels' : ch === 'WHATSAPP' ? 'WhatsApp' : 'Email'}
              </button>
            ))}
          </div>
          <Button variant="outline" size="sm" onClick={() => refetch()} disabled={isFetching} className="h-8 text-xs">
            <RefreshCw className={`h-3.5 w-3.5 mr-1 ${isFetching ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
          <Button size="sm" onClick={() => setIsComposeOpen(true)} className="h-8 text-xs font-semibold">
            <Plus className="h-3.5 w-3.5 mr-1" />
            New Email
          </Button>
        </div>
      </div>

      {/* 3-Pane WhatsApp-Web-Inspired Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 h-[calc(100vh-145px)] min-h-[640px]">
        {/* PANE 1: Conversation List & View Filters */}
        <Card
          className={`flex flex-col overflow-hidden border border-border/80 ${
            selectedConversationId ? 'hidden lg:flex lg:col-span-3' : 'flex lg:col-span-3'
          }`}
        >
          <div className="p-2.5 border-b bg-muted/20 space-y-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search business, WhatsApp, email..."
                className="pl-8 h-8 text-xs"
              />
            </div>

            <div className="flex items-center space-x-1 overflow-x-auto pb-1 text-[10px]">
              {VIEW_TABS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setViewFilter(tab.id)}
                  className={`px-2 py-0.5 rounded-full font-semibold whitespace-nowrap ${
                    viewFilter === tab.id
                      ? 'bg-primary text-primary-foreground'
                      : 'bg-muted text-muted-foreground hover:bg-muted/80'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-border/40">
            {isListLoading ? (
              <LoadingState message="Loading conversations..." />
            ) : filteredConversations.length === 0 ? (
              <EmptyState icon={MessageSquare} title="No conversations" description="Try another channel or filter." />
            ) : (
              filteredConversations.map((c: any) => {
                const isSelected = selectedConversationId === c.id;
                const displayName = getLeadDisplayName(c.lead);
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelectedConversationId(c.id)}
                    className={`w-full text-left p-3 text-xs transition hover:bg-muted/60 flex items-start space-x-2.5 ${
                      isSelected ? 'bg-muted/80 border-l-4 border-l-primary' : ''
                    }`}
                  >
                    <div className="w-9 h-9 rounded-full bg-primary/15 text-primary font-bold text-xs flex items-center justify-center shrink-0">
                      {getInitials(displayName)}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between">
                        <span className="font-bold truncate max-w-[125px]">{displayName}</span>
                        <span className="text-[10px] text-muted-foreground font-mono">
                          {formatDate(c.lastMessageAt)}
                        </span>
                      </div>
                      <div className="text-[11px] text-muted-foreground truncate mt-0.5">
                        {c.lastMessage?.isOutgoing ? 'You: ' : ''}
                        {c.lastMessage?.textBody || c.subject}
                      </div>
                      <div className="mt-1.5 flex items-center justify-between">
                        <div className="flex items-center space-x-1">
                          <Badge variant={c.channel === 'WHATSAPP' ? 'success' : 'outline'} className="text-[9px] px-1.5 py-0">
                            {c.channel}
                          </Badge>
                          <Badge variant={c.assignedTo === 'AI' ? 'info' : 'secondary'} className="text-[9px] px-1.5 py-0">
                            {c.assignedTo}
                          </Badge>
                        </div>
                        {c.unreadCount > 0 && (
                          <span className="h-4 min-w-4 px-1 rounded-full bg-emerald-600 text-white text-[10px] font-bold flex items-center justify-center">
                            {c.unreadCount}
                          </span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </Card>

        {/* PANE 2: Main Chat / Message Stream */}
        <Card
          className={`flex flex-col overflow-hidden border border-border/80 ${
            selectedConversationId ? 'flex lg:col-span-6' : 'hidden lg:flex lg:col-span-6'
          }`}
        >
          {!selectedConversationId ? (
            <div className="flex h-full items-center justify-center p-8">
              <EmptyState
                icon={MessageSquare}
                title="Select a conversation"
                description="Manage WhatsApp chats, voice notes, templates, email threads, and AI handover from one place."
              />
            </div>
          ) : isThreadLoading ? (
            <LoadingState message="Loading messages..." />
          ) : (
            <div className="flex flex-col h-full">
              {/* Chat Header */}
              <div className="p-3 border-b bg-card flex items-center justify-between gap-2">
                <div className="flex items-center space-x-2 min-w-0">
                  <Button variant="ghost" size="sm" onClick={() => setSelectedConversationId(null)} className="lg:hidden h-8 px-2">
                    <ArrowLeft className="h-4 w-4" />
                  </Button>
                  <div className="w-8 h-8 rounded-full bg-primary/15 text-primary font-bold text-xs flex items-center justify-center shrink-0">
                    {getInitials(getLeadDisplayName(activeConversation?.lead))}
                  </div>
                  <div className="min-w-0">
                    <div className="font-bold text-xs truncate">{getLeadDisplayName(activeConversation?.lead)}</div>
                    <div className="text-[10px] text-muted-foreground flex items-center space-x-1.5">
                      <span>{activeConversation?.channel}</span>
                      {isWhatsApp && (
                        <>
                          <span>·</span>
                          <span className={activeConversation?.within24hWindow ? 'text-emerald-600 font-semibold' : 'text-amber-600 font-semibold'}>
                            {activeConversation?.within24hWindow ? '24h Window Open' : '24h Closed (Templates Only)'}
                          </span>
                        </>
                      )}
                    </div>
                  </div>
                </div>

                {/* AI / Human Takeover & Call Shortcut */}
                <div className="flex items-center space-x-1.5 shrink-0">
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
                    className="h-7 px-2 text-[11px]"
                  >
                    {activeConversation?.assignedTo === 'HUMAN' ? (
                      <>
                        <UserCheck className="h-3 w-3 mr-1" /> Human Mode (Resume AI)
                      </>
                    ) : (
                      <>
                        <Bot className="h-3 w-3 mr-1" /> AI Active (Take Over)
                      </>
                    )}
                  </Button>

                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => router.push('/calls')}
                    className="h-7 px-2 text-[11px]"
                    title="Open Calls Console"
                  >
                    <PhoneCall className="h-3 w-3" />
                  </Button>

                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      if (confirm('Delete this conversation thread?')) {
                        deleteConversationMutation.mutate(activeConversation.id);
                      }
                    }}
                    className="h-7 px-2 text-muted-foreground hover:text-destructive"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              {/* Message Bubbles */}
              <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-muted/10">
                {timeline.map((m: any) => {
                  const bubbleClass = m.isOutgoing
                    ? 'ml-auto bg-emerald-600 text-white rounded-2xl rounded-br-sm'
                    : 'mr-auto bg-card border text-foreground rounded-2xl rounded-bl-sm';
                  return (
                    <div key={`${m.sourceChannel}-${m.id}`} className={`max-w-[82%] p-3 text-xs shadow-sm space-y-1.5 ${bubbleClass}`}>
                      <div className="flex items-center justify-between gap-3 text-[10px] opacity-80">
                        <span className="font-semibold">
                          {m.isOutgoing ? (m.sentBy === 'AI' ? 'Shaliach AI' : m.fromName || user?.name || 'You') : m.fromName || m.fromNumber || 'Prospect'}
                        </span>
                        <span className="flex items-center space-x-1 font-mono">
                          <span>{formatDate(m.sentAt || m.receivedAt || m.createdAt)}</span>
                          {m.isOutgoing && m.sourceChannel === 'WHATSAPP' && (
                            m.status === 'read' ? (
                              <CheckCheck className="h-3.5 w-3.5 text-sky-200" />
                            ) : m.status === 'delivered' ? (
                              <CheckCheck className="h-3.5 w-3.5" />
                            ) : (
                              <Check className="h-3.5 w-3.5" />
                            )
                          )}
                        </span>
                      </div>

                      {/* Media Rendering (Image / Audio / Voice Note / Video / Document) */}
                      {m.mediaUrl && (m.messageType === 'image' || m.mediaMimeType?.startsWith('image/')) && (
                        <img src={m.mediaUrl} alt="Attachment" className="rounded-lg max-h-56 object-contain border border-white/20" />
                      )}
                      {m.mediaUrl && (m.messageType === 'voice' || m.messageType === 'audio' || m.mediaMimeType?.startsWith('audio/')) && (
                        <audio controls src={m.mediaUrl} className="w-full max-w-[260px] h-8" />
                      )}
                      {m.mediaUrl && m.messageType === 'video' && (
                        <video controls src={m.mediaUrl} className="rounded-lg max-h-56 w-full" />
                      )}
                      {m.mediaUrl && m.messageType === 'document' && (
                        <a
                          href={m.mediaUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center space-x-1.5 px-2.5 py-1.5 rounded border border-current/25 text-xs underline"
                        >
                          <FileText className="h-3.5 w-3.5" />
                          <span>{m.mediaFilename || 'Download Document'}</span>
                          <Download className="h-3 w-3" />
                        </a>
                      )}

                      {m.textBody && <p className="whitespace-pre-line leading-relaxed">{m.textBody}</p>}

                      {m.quotedText && (
                        <div>
                          <button
                            type="button"
                            onClick={() => setExpandedQuotes((p) => ({ ...p, [m.id]: !p[m.id] }))}
                            className="text-[10px] underline opacity-75"
                          >
                            {expandedQuotes[m.id] ? 'Hide quoted history' : 'Show quoted history'}
                          </button>
                          {expandedQuotes[m.id] && (
                            <div className="mt-1 p-2 rounded bg-muted/40 text-[10px] whitespace-pre-line font-mono text-muted-foreground">
                              {m.quotedText}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* Unified Composer */}
              <div className="p-3 border-t bg-card space-y-2">
                {/* Action Toolbar: AI Draft, Media, Voice Note, Templates, Interactive */}
                <div className="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
                  <div className="flex items-center space-x-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={aiGenerateMutation.isPending}
                      onClick={() =>
                        aiGenerateMutation.mutate({
                          message: timeline[timeline.length - 1]?.textBody || 'Respond to this prospect',
                          channel: activeConversation.channel || 'EMAIL',
                          businessName: activeConversation.lead?.businessName || 'Prospect',
                          category: activeConversation.lead?.category || 'business',
                        })
                      }
                      className="h-7 px-2 text-[11px]"
                    >
                      <Sparkles className="h-3 w-3 mr-1 text-purple-600" />
                      {aiGenerateMutation.isPending ? 'Drafting...' : 'AI Reply'}
                    </Button>

                    {isWhatsApp && (
                      <>
                        <input
                          ref={mediaFileInputRef}
                          type="file"
                          className="hidden"
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) handleUploadWaMedia(f);
                            e.target.value = '';
                          }}
                        />
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => mediaFileInputRef.current?.click()}
                          className="h-7 px-2 text-[11px]"
                        >
                          <Paperclip className="h-3 w-3 mr-1" /> Media
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant={isRecording ? 'destructive' : 'outline'}
                          onClick={toggleVoiceNoteRecording}
                          className="h-7 px-2 text-[11px]"
                        >
                          {isRecording ? <Square className="h-3 w-3 mr-1" /> : <Mic className="h-3 w-3 mr-1" />}
                          {isRecording ? 'Stop & Send' : 'Voice Note'}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => setIsTemplateModalOpen(true)}
                          className="h-7 px-2 text-[11px]"
                        >
                          <LayoutTemplate className="h-3 w-3 mr-1" /> Template
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => setIsInteractiveOpen(true)}
                          className="h-7 px-2 text-[11px]"
                        >
                          <MousePointerClick className="h-3 w-3 mr-1" /> Buttons
                        </Button>
                      </>
                    )}
                  </div>

                  {!isWhatsApp && (
                    <div className="flex items-center space-x-1">
                      <button
                        type="button"
                        onClick={() => setReplyBody((p) => `${p ? p + '\n\n' : ''}https://www.loom.com/share/c8efd0866bcc42ddb4ab7db3a3cb0a09`)}
                        className="px-2 py-0.5 rounded border hover:bg-muted text-[10px] flex items-center"
                      >
                        <Video className="h-3 w-3 mr-1" /> Loom
                      </button>
                      <button
                        type="button"
                        onClick={() => setReplyBody((p) => `${p ? p + '\n\n' : ''}Portfolio: ${mainSiteUrl}`)}
                        className="px-2 py-0.5 rounded border hover:bg-muted text-[10px] flex items-center"
                      >
                        <Briefcase className="h-3 w-3 mr-1" /> Portfolio
                      </button>
                    </div>
                  )}
                </div>

                {!isWhatsApp && (
                  <Input
                    value={replySubject}
                    onChange={(e) => setReplySubject(e.target.value)}
                    placeholder="Subject..."
                    className="h-7 text-xs font-semibold"
                  />
                )}

                <div className="flex items-end space-x-2">
                  <Textarea
                    value={replyBody}
                    onChange={(e) => setReplyBody(e.target.value)}
                    placeholder={isWhatsApp ? 'Write a WhatsApp message...' : 'Write your email reply...'}
                    className="min-h-[68px] text-xs flex-1"
                  />
                  <Button
                    onClick={handleSendUnifiedMessage}
                    disabled={!replyBody.trim() || sendEmailReplyMutation.isPending || sendWaTextMutation.isPending}
                    className="h-10 px-4 text-xs font-semibold"
                  >
                    <Send className="h-3.5 w-3.5 mr-1" /> Send
                  </Button>
                </div>
              </div>
            </div>
          )}
        </Card>

        {/* PANE 3: Right Business Profile, Research & Sales Context */}
        <Card className="hidden lg:flex lg:col-span-3 flex-col overflow-y-auto border border-border/80 p-3.5 space-y-4 text-xs">
          {!activeConversation?.lead ? (
            <div className="text-muted-foreground text-center py-10">
              Select a conversation to view prospect intelligence.
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between border-b pb-3">
                <div className="min-w-0">
                  <div className="font-bold text-sm truncate">{activeConversation.lead.businessName}</div>
                  <div className="text-[11px] text-muted-foreground">{activeConversation.lead.category || 'Business'}</div>
                </div>
                {activeConversation.lead.leadScore !== null && activeConversation.lead.leadScore !== undefined && (
                  <div className="text-right shrink-0">
                    <div className="font-black text-sm text-primary">{activeConversation.lead.leadScore}/100</div>
                    {activeConversation.lead.priority && <StatusBadge status={activeConversation.lead.priority} />}
                  </div>
                )}
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-muted-foreground flex items-center">
                    <MapPin className="h-3.5 w-3.5 mr-1" /> Location
                  </span>
                  <span className="text-right">
                    {[activeConversation.lead.city, activeConversation.lead.country].filter(Boolean).join(', ') || 'N/A'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-muted-foreground flex items-center">
                    <Globe className="h-3.5 w-3.5 mr-1" /> Website
                  </span>
                  {activeConversation.lead.website ? (
                    <a
                      href={activeConversation.lead.website}
                      target="_blank"
                      rel="noreferrer"
                      className="text-primary underline truncate max-w-[140px]"
                    >
                      {activeConversation.lead.website.replace(/^https?:\/\//, '')}
                    </a>
                  ) : (
                    <span>None</span>
                  )}
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-muted-foreground flex items-center">
                    <Mail className="h-3.5 w-3.5 mr-1" /> Contact
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard.writeText(activeConversation.lead.whatsappNumber || activeConversation.lead.email || '');
                      setCopiedContact(true);
                      setTimeout(() => setCopiedContact(false), 1500);
                    }}
                    className="font-mono text-[11px] flex items-center hover:text-primary"
                  >
                    <span className="truncate max-w-[145px]">
                      {activeConversation.lead.whatsappNumber || activeConversation.lead.email || 'N/A'}
                    </span>
                    {copiedContact ? <Check className="h-3 w-3 ml-1 text-emerald-600" /> : <Copy className="h-3 w-3 ml-1" />}
                  </button>
                </div>
              </div>

              <div className="border-t pt-3 space-y-1.5">
                <label className="font-semibold text-muted-foreground flex items-center">
                  <Target className="h-3.5 w-3.5 mr-1" /> Sales Stage
                </label>
                <select
                  value={activeConversation.lead.crmStatus || 'IMPORTED'}
                  onChange={(e) =>
                    updateLeadStageMutation.mutate({
                      leadId: activeConversation.lead.id,
                      status: e.target.value,
                    })
                  }
                  className="w-full h-8 rounded border border-input bg-background px-2 text-xs"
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

              {activeConversation.lead.researchSummary?.opportunitiesDetected && (
                <div className="border-t pt-3 space-y-1.5">
                  <div className="font-semibold text-muted-foreground">Opportunities Detected</div>
                  <ul className="list-disc pl-4 space-y-1 text-[11px] text-foreground">
                    {activeConversation.lead.researchSummary.opportunitiesDetected.slice(0, 4).map((o: string, idx: number) => (
                      <li key={idx}>{o}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="border-t pt-3 space-y-1.5">
                <div className="font-semibold text-muted-foreground">Notes</div>
                <p className="p-2 rounded bg-muted/40 text-[11px] min-h-[48px]">
                  {activeConversation.lead.notes || 'No conversation notes yet.'}
                </p>
              </div>

              <div className="border-t pt-3">
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    if (confirm('Suppress and opt out this contact?')) {
                      suppressLeadMutation.mutate(activeConversation.lead.id);
                    }
                  }}
                  className="w-full h-8 text-xs"
                >
                  <ShieldBan className="h-3.5 w-3.5 mr-1.5" /> Opt Out / Suppress
                </Button>
              </div>
            </>
          )}
        </Card>
      </div>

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
            <Button variant="outline" size="sm" onClick={() => setIsTemplateModalOpen(false)}>Cancel</Button>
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

      {/* WhatsApp Interactive Buttons Modal */}
      <Dialog open={isInteractiveOpen} onOpenChange={setIsInteractiveOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold">Send Interactive Quick-Reply Buttons</DialogTitle>
          </DialogHeader>
          <div className="space-y-2 py-2 text-xs">
            <Textarea value={interactiveBody} onChange={(e) => setInteractiveBody(e.target.value)} className="min-h-[80px] text-xs" />
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsInteractiveOpen(false)}>Cancel</Button>
            <Button
              size="sm"
              disabled={!activeConversation?.id || sendInteractiveMutation.isPending}
              onClick={() =>
                sendInteractiveMutation.mutate({
                  conversationId: activeConversation.id,
                  bodyText: interactiveBody,
                  buttons: [
                    { id: 'yes_preview', title: 'Yes, send idea' },
                    { id: 'pricing_info', title: 'Share pricing' },
                    { id: 'call_me', title: 'Schedule chat' },
                  ],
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
                <select value={composeSenderId} onChange={(e) => setComposeSenderId(e.target.value)} className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs">
                  {senders.map((s: any) => (
                    <option key={s.id} value={s.id}>{s.fromName} &lt;{s.fromEmail}&gt;</option>
                  ))}
                </select>
              </div>
            )}
            <Input type="email" value={composeTo} onChange={(e) => setComposeTo(e.target.value)} placeholder="prospect@business.com" className="h-8 text-xs font-mono" />
            <Input value={composeSubject} onChange={(e) => setComposeSubject(e.target.value)} placeholder="Subject" className="h-8 text-xs font-semibold" />
            <Textarea value={composeBody} onChange={(e) => setComposeBody(e.target.value)} placeholder="Hi, just curious — are you the owner of..." className="min-h-[120px] text-xs" />
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setIsComposeOpen(false)}>Cancel</Button>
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
