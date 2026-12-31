'use client';

import React, { useState, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';
import {
  Card,
  CardHeader,
  CardTitle,
  CardContent,
  CardDescription,
  Button,
  Input,
  Textarea,
  StatusBadge,
  Badge,
  LoadingState,
  EmptyState,
  formatDate,
} from '@shaliach/ui';
import {
  PhoneCall,
  PhoneIncoming,
  PhoneOff,
  PhoneMissed,
  ShieldAlert,
  Mic,
  Bot,
  UserCheck,
  FileText,
  RefreshCw,
  CheckCircle2,
} from 'lucide-react';

export default function CallsPage() {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [selectedCall, setSelectedCall] = useState<any | null>(null);
  const [operatorNotes, setOperatorNotes] = useState('');
  const [transcriptInput, setTranscriptInput] = useState('');
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const peerRef = useRef<RTCPeerConnection | null>(null);

  const { data: eligibility } = useQuery({
    queryKey: ['calling-eligibility'],
    queryFn: () => apiFetch('/api/calls/eligibility'),
  });

  const { data: callsData, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['calls', statusFilter],
    queryFn: () => apiFetch(`/api/calls?status=${statusFilter}`),
    refetchInterval: 8000,
  });

  const callActionMutation = useMutation({
    mutationFn: ({ callId, action, sdpAnswer, handlerType }: any) =>
      apiFetch(`/api/calls/${callId}/action`, {
        method: 'POST',
        body: JSON.stringify({ action, sdpAnswer, handlerType }),
      }),
    onSuccess: (updated) => {
      setSelectedCall(updated);
      queryClient.invalidateQueries({ queryKey: ['calls'] });
      setActionMsg(`Call status updated to ${updated.status}`);
    },
    onError: (err: any) => {
      setActionMsg(`Call control notice: ${err.message}`);
    },
  });

  const transferMutation = useMutation({
    mutationFn: ({ callId, targetHandler }: any) =>
      apiFetch(`/api/calls/${callId}/transfer`, {
        method: 'POST',
        body: JSON.stringify({ targetHandler }),
      }),
    onSuccess: (updated) => {
      setSelectedCall(updated);
      queryClient.invalidateQueries({ queryKey: ['calls'] });
      setActionMsg(`Call transferred to ${updated.handlerType}`);
    },
  });

  const saveNotesMutation = useMutation({
    mutationFn: ({ callId, operatorNotes, transcript }: any) =>
      apiFetch(`/api/calls/${callId}/notes`, {
        method: 'PUT',
        body: JSON.stringify({ operatorNotes, transcript }),
      }),
    onSuccess: (updated) => {
      setSelectedCall(updated);
      queryClient.invalidateQueries({ queryKey: ['calls'] });
      setActionMsg('Call notes & AI summary saved.');
    },
  });

  const handleBrowserAnswer = async (call: any) => {
    setActionMsg(null);
    try {
      // Generate real browser WebRTC answer if microphone/RTCPeerConnection is available
      if (typeof window !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const pc = new RTCPeerConnection();
        stream.getTracks().forEach((t) => pc.addTrack(t, stream));
        peerRef.current = pc;
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        callActionMutation.mutate({
          callId: call.id,
          action: 'accept',
          sdpAnswer: offer.sdp || '',
          handlerType: 'HUMAN',
        });
      } else {
        setActionMsg('Browser microphone access is required for live WebRTC audio answering.');
      }
    } catch (err: any) {
      setActionMsg(`Microphone/WebRTC setup failed: ${err.message}`);
    }
  };

  const calls = callsData?.items || [];
  const ringingCalls = calls.filter((c: any) => c.status === 'RINGING');
  const missedCalls = calls.filter((c: any) => c.status === 'MISSED');

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground flex items-center">
            <PhoneCall className="h-6 w-6 mr-2 text-primary" />
            WhatsApp Voice Calling &amp; Call Records
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Official Meta Cloud API calling console, browser human answering, AI voice handoff, and missed-call tracking.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => refetch()} disabled={isFetching} className="text-xs h-8">
          <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${isFetching ? 'animate-spin' : ''}`} />
          Refresh Calls
        </Button>
      </div>

      {/* Meta Eligibility & Coexistence Status Card */}
      {eligibility && (
        <Card className="border-border/80 shadow-sm">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold flex items-center">
              <ShieldAlert className="h-4 w-4 mr-2 text-amber-500" />
              Meta Calling API Eligibility &amp; Capabilities
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="flex flex-wrap gap-2">
              <Badge variant={eligibility.inboundSupported ? 'success' : 'secondary'}>
                Inbound Calls: {eligibility.inboundSupported ? 'Enabled' : 'Not Active'}
              </Badge>
              <Badge variant={eligibility.outboundSupported ? 'success' : 'warning'}>
                Outbound Calls: {eligibility.outboundSupported ? 'Supported' : 'Restricted / Pending'}
              </Badge>
              <Badge variant="outline">Coexistence Mode: {eligibility.coexistenceMode ? 'ON (Calls on Phone App Only)' : 'OFF (Cloud API)'}</Badge>
              <Badge variant="secondary">Video Calling: Planned by Meta (Unsupported on Cloud API)</Badge>
            </div>
            {(eligibility.notes || []).length > 0 && (
              <ul className="list-disc pl-4 text-[11px] text-muted-foreground space-y-0.5 pt-1">
                {eligibility.notes.map((n: string, i: number) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}

      {actionMsg && (
        <div className="p-3 rounded-lg border bg-muted/40 text-xs flex items-center space-x-2">
          <CheckCircle2 className="h-4 w-4 text-primary shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {/* Active Ringing Calls Alert */}
      {ringingCalls.length > 0 && (
        <div className="space-y-2">
          {ringingCalls.map((rc: any) => (
            <Card key={rc.id} className="border-emerald-500/40 bg-emerald-500/10 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex items-center space-x-3 text-xs">
                <div className="h-10 w-10 rounded-full bg-emerald-600 text-white flex items-center justify-center animate-pulse">
                  <PhoneIncoming className="h-5 w-5" />
                </div>
                <div>
                  <div className="font-bold text-sm text-foreground">{rc.businessName}</div>
                  <div className="text-muted-foreground font-mono">{rc.fromNumber} · Room: {rc.livekitRoomName}</div>
                </div>
              </div>
              <div className="flex items-center space-x-2">
                <Button size="sm" onClick={() => handleBrowserAnswer(rc)} className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs">
                  <Mic className="h-3.5 w-3.5 mr-1" /> Answer in Browser
                </Button>
                <Button
                  size="sm"
                  variant="destructive"
                  onClick={() => callActionMutation.mutate({ callId: rc.id, action: 'reject' })}
                  className="text-xs"
                >
                  <PhoneOff className="h-3.5 w-3.5 mr-1" /> Reject
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      {/* Filter Tabs & Call Records Grid */}
      <div className="flex items-center space-x-2 overflow-x-auto text-xs">
        {['ALL', 'RINGING', 'ACTIVE', 'MISSED', 'COMPLETED', 'FAILED'].map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setStatusFilter(st)}
            className={`px-3 py-1 rounded-full font-medium transition-colors ${
              statusFilter === st ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:bg-muted/80'
            }`}
          >
            {st} {st === 'MISSED' && missedCalls.length > 0 ? `(${missedCalls.length})` : ''}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <Card className="lg:col-span-6 p-3 space-y-2 max-h-[560px] overflow-y-auto">
          {isLoading ? (
            <LoadingState message="Loading call history..." />
          ) : calls.length === 0 ? (
            <EmptyState
              icon={PhoneMissed}
              title="No call records yet"
              description="Incoming and outgoing Meta WhatsApp Cloud API calls will appear here in real time."
            />
          ) : (
            calls.map((c: any) => (
              <button
                key={c.id}
                type="button"
                onClick={() => {
                  setSelectedCall(c);
                  setOperatorNotes(c.operatorNotes || '');
                  setTranscriptInput(c.transcript || '');
                }}
                className={`w-full text-left p-3 rounded-lg border transition-colors text-xs space-y-1 ${
                  selectedCall?.id === c.id ? 'bg-muted border-primary' : 'hover:bg-muted/40'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-foreground">{c.businessName}</span>
                  <StatusBadge status={c.status} />
                </div>
                <div className="flex items-center justify-between text-[11px] text-muted-foreground font-mono">
                  <span>{c.direction} · {c.fromNumber || c.toNumber}</span>
                  <span>{c.durationSeconds}s · {formatDate(c.startedAt)}</span>
                </div>
              </button>
            ))
          )}
        </Card>

        <Card className="lg:col-span-6 p-4">
          {!selectedCall ? (
            <EmptyState
              icon={FileText}
              title="Select a call record"
              description="View transcripts, AI summaries, human handover controls, and call notes."
            />
          ) : (
            <div className="space-y-4 text-xs">
              <div className="flex items-center justify-between border-b pb-3">
                <div>
                  <h3 className="font-bold text-sm">{selectedCall.businessName}</h3>
                  <p className="text-[11px] text-muted-foreground font-mono">
                    Meta Call ID: {selectedCall.metaCallId} · Handler: {selectedCall.handlerType}
                  </p>
                </div>
                <div className="flex space-x-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => transferMutation.mutate({ callId: selectedCall.id, targetHandler: 'HUMAN' })}
                    className="h-7 text-[11px]"
                  >
                    <UserCheck className="h-3 w-3 mr-1" /> Take Over (Human)
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => transferMutation.mutate({ callId: selectedCall.id, targetHandler: 'AI' })}
                    className="h-7 text-[11px]"
                  >
                    <Bot className="h-3 w-3 mr-1" /> Hand to AI
                  </Button>
                  {selectedCall.status === 'ACTIVE' && (
                    <Button
                      size="sm"
                      variant="destructive"
                      onClick={() => callActionMutation.mutate({ callId: selectedCall.id, action: 'terminate' })}
                      className="h-7 text-[11px]"
                    >
                      <PhoneOff className="h-3 w-3 mr-1" /> End Call
                    </Button>
                  )}
                </div>
              </div>

              {selectedCall.aiSummary && (
                <div className="p-3 rounded-lg bg-primary/5 border border-primary/20 space-y-1">
                  <div className="font-semibold text-primary">AI Call Summary</div>
                  <p className="whitespace-pre-line leading-relaxed">{selectedCall.aiSummary}</p>
                </div>
              )}

              <div className="space-y-1">
                <label className="font-semibold text-muted-foreground">Call Transcript</label>
                <Textarea
                  value={transcriptInput}
                  onChange={(e) => setTranscriptInput(e.target.value)}
                  placeholder="Call transcript appears automatically during voice sessions or can be pasted for AI summarization..."
                  className="min-h-[110px] text-xs font-mono"
                />
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-muted-foreground">Operator Notes</label>
                <Textarea
                  value={operatorNotes}
                  onChange={(e) => setOperatorNotes(e.target.value)}
                  placeholder="Add pricing agreements, objections, or next steps..."
                  className="min-h-[80px] text-xs"
                />
              </div>

              <Button
                size="sm"
                disabled={saveNotesMutation.isPending}
                onClick={() =>
                  saveNotesMutation.mutate({
                    callId: selectedCall.id,
                    operatorNotes,
                    transcript: transcriptInput,
                  })
                }
                className="w-full font-semibold"
              >
                {saveNotesMutation.isPending ? 'Saving...' : 'Save Notes & Generate AI Summary'}
              </Button>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
