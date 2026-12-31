'use client';

import React, { useState } from 'react';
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
  Badge,
  StatusBadge,
  Tabs,
  TabsList,
  TabsTrigger,
  TabsContent,
  LoadingState,
  formatDate,
} from '@shaliach/ui';
import {
  Bot,
  Plus,
  Trash2,
  ShieldCheck,
  Sparkles,
  Clock,
  Ban,
  AlertTriangle,
} from 'lucide-react';

export default function AiSalesAgentPage() {
  const queryClient = useQueryClient();
  const [kbForm, setKbForm] = useState({
    category: 'SERVICE',
    title: '',
    content: '',
    currency: 'USD',
    standardPrice: '',
    minPrice: '',
    maxDiscountPct: '15',
    deliveryTimeline: '',
    requiresManualApproval: false,
  });

  // Sandbox tester
  const [testBusiness, setTestBusiness] = useState('Nok Bistro');
  const [testCategory, setTestCategory] = useState('Restaurants and premium dining');
  const [testChannel, setTestChannel] = useState('WHATSAPP');
  const [testMsg, setTestMsg] = useState('Yes, I am the owner. How much for a booking website?');
  const [testResult, setTestResult] = useState<any | null>(null);

  const { data: kbData, isLoading: isKbLoading } = useQuery({
    queryKey: ['sales-knowledge'],
    queryFn: () => apiFetch('/api/sales-agent/knowledge'),
  });

  const { data: followUpsData, isLoading: isFupLoading } = useQuery({
    queryKey: ['follow-ups'],
    queryFn: () => apiFetch('/api/sales-agent/follow-ups'),
  });

  const addKnowledgeMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/sales-agent/knowledge', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-knowledge'] });
      setKbForm({
        category: 'SERVICE',
        title: '',
        content: '',
        currency: 'USD',
        standardPrice: '',
        minPrice: '',
        maxDiscountPct: '15',
        deliveryTimeline: '',
        requiresManualApproval: false,
      });
    },
  });

  const deleteKnowledgeMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/sales-agent/knowledge/${id}`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['sales-knowledge'] }),
  });

  const testReplyMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/sales-agent/test-reply', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res) => setTestResult(res),
  });

  const cancelFollowUpMutation = useMutation({
    mutationFn: (leadId: string) =>
      apiFetch(`/api/sales-agent/follow-ups/cancel/${leadId}`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['follow-ups'] }),
  });

  const handleSaveKb = (e: React.FormEvent) => {
    e.preventDefault();
    if (!kbForm.title.trim() || !kbForm.content.trim()) return;
    addKnowledgeMutation.mutate({
      category: kbForm.category,
      title: kbForm.title,
      content: kbForm.content,
      currency: kbForm.currency,
      standardPrice: kbForm.standardPrice ? Number(kbForm.standardPrice) : null,
      minPrice: kbForm.minPrice ? Number(kbForm.minPrice) : null,
      maxDiscountPct: Number(kbForm.maxDiscountPct || 10),
      deliveryTimeline: kbForm.deliveryTimeline || null,
      requiresManualApproval: kbForm.requiresManualApproval,
      isActive: true,
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground flex items-center">
          <Bot className="h-6 w-6 mr-2 text-primary" />
          AI Sales Agent, Knowledge Base &amp; Follow-Ups
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Control verified FixHubTech offers, strict minimum pricing floors, human escalation triggers, and automated follow-ups.
        </p>
      </div>

      <Tabs defaultValue="kb">
        <TabsList>
          <TabsTrigger value="kb">Sales Knowledge &amp; Pricing</TabsTrigger>
          <TabsTrigger value="sandbox">AI Agent Simulator</TabsTrigger>
          <TabsTrigger value="followups">Follow-Up Manager</TabsTrigger>
        </TabsList>

        {/* Tab 1: Knowledge Base & Pricing Guardrails */}
        <TabsContent value="kb" className="pt-4 space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <Card className="lg:col-span-5 shadow-sm">
              <CardHeader>
                <CardTitle className="text-base font-bold flex items-center">
                  <Plus className="h-4 w-4 mr-1.5 text-primary" />
                  Add Verified Service / Policy
                </CardTitle>
                <CardDescription className="text-xs">
                  The AI strictly grounds replies in these entries and enforces min_price floors programmatically.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleSaveKb} className="space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <label className="font-semibold">Category</label>
                      <select
                        value={kbForm.category}
                        onChange={(e) => setKbForm({ ...kbForm, category: e.target.value })}
                        className="w-full h-8 rounded border border-input bg-background px-2 text-xs"
                      >
                        <option value="SERVICE">SERVICE</option>
                        <option value="PRICING">PRICING</option>
                        <option value="COMPANY">COMPANY</option>
                        <option value="PORTFOLIO">PORTFOLIO</option>
                        <option value="FAQ">FAQ</option>
                        <option value="OBJECTION">OBJECTION</option>
                        <option value="POLICY">POLICY</option>
                      </select>
                    </div>
                    <div className="space-y-1">
                      <label className="font-semibold">Currency</label>
                      <Input
                        value={kbForm.currency}
                        onChange={(e) => setKbForm({ ...kbForm, currency: e.target.value })}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="space-y-1">
                    <label className="font-semibold">Title *</label>
                    <Input
                      value={kbForm.title}
                      onChange={(e) => setKbForm({ ...kbForm, title: e.target.value })}
                      placeholder="e.g. Restaurant Booking & Menu Website"
                      className="h-8 text-xs"
                      required
                    />
                  </div>

                  <div className="space-y-1">
                    <label className="font-semibold">Verified Details *</label>
                    <Textarea
                      value={kbForm.content}
                      onChange={(e) => setKbForm({ ...kbForm, content: e.target.value })}
                      placeholder="Exact scope, deliverables, and rules..."
                      className="min-h-[80px] text-xs"
                      required
                    />
                  </div>

                  <div className="grid grid-cols-3 gap-2">
                    <div className="space-y-1">
                      <label className="font-semibold">Standard $</label>
                      <Input
                        type="number"
                        value={kbForm.standardPrice}
                        onChange={(e) => setKbForm({ ...kbForm, standardPrice: e.target.value })}
                        placeholder="1800"
                        className="h-8 text-xs"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="font-semibold">Minimum $</label>
                      <Input
                        type="number"
                        value={kbForm.minPrice}
                        onChange={(e) => setKbForm({ ...kbForm, minPrice: e.target.value })}
                        placeholder="1200"
                        className="h-8 text-xs"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="font-semibold">Max Disc %</label>
                      <Input
                        type="number"
                        value={kbForm.maxDiscountPct}
                        onChange={(e) => setKbForm({ ...kbForm, maxDiscountPct: e.target.value })}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="space-y-1">
                    <label className="font-semibold">Delivery Timeline</label>
                    <Input
                      value={kbForm.deliveryTimeline}
                      onChange={(e) => setKbForm({ ...kbForm, deliveryTimeline: e.target.value })}
                      placeholder="e.g. 10-14 business days"
                      className="h-8 text-xs"
                    />
                  </div>

                  <label className="flex items-center space-x-2 cursor-pointer pt-1">
                    <input
                      type="checkbox"
                      checked={kbForm.requiresManualApproval}
                      onChange={(e) => setKbForm({ ...kbForm, requiresManualApproval: e.target.checked })}
                    />
                    <span>Always escalate to Joshua before quoting final price</span>
                  </label>

                  <Button type="submit" size="sm" disabled={addKnowledgeMutation.isPending} className="w-full font-semibold">
                    {addKnowledgeMutation.isPending ? 'Saving...' : 'Add Knowledge Entry'}
                  </Button>
                </form>
              </CardContent>
            </Card>

            <div className="lg:col-span-7 space-y-3">
              {isKbLoading ? (
                <LoadingState message="Loading FixHubTech knowledge base..." />
              ) : (
                (kbData?.items || []).map((entry: any) => (
                  <Card key={entry.id} className="p-4 text-xs space-y-2 shadow-sm">
                    <div className="flex items-start justify-between">
                      <div className="space-y-1">
                        <div className="flex items-center space-x-2">
                          <Badge variant="info">{entry.category}</Badge>
                          <span className="font-bold text-sm">{entry.title}</span>
                          {entry.requiresManualApproval && (
                            <Badge variant="warning">Manual Approval Required</Badge>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => deleteKnowledgeMutation.mutate(entry.id)}
                        className="text-muted-foreground hover:text-destructive"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                    <p className="text-muted-foreground leading-relaxed">{entry.content}</p>
                    {(entry.standardPrice !== null || entry.minPrice !== null || entry.deliveryTimeline) && (
                      <div className="flex flex-wrap gap-3 pt-1 border-t text-[11px] font-mono">
                        {entry.standardPrice !== null && (
                          <span>Standard: {entry.currency} {entry.standardPrice.toLocaleString()}</span>
                        )}
                        {entry.minPrice !== null && (
                          <span className="text-emerald-600 font-semibold">
                            Min Floor: {entry.currency} {entry.minPrice.toLocaleString()}
                          </span>
                        )}
                        <span>Max Discount: {entry.maxDiscountPct}%</span>
                        {entry.deliveryTimeline && <span>Timeline: {entry.deliveryTimeline}</span>}
                      </div>
                    )}
                  </Card>
                ))
              )}
            </div>
          </div>
        </TabsContent>

        {/* Tab 2: Grounded AI Sandbox Tester */}
        <TabsContent value="sandbox" className="pt-4">
          <Card className="shadow-sm max-w-2xl">
            <CardHeader>
              <CardTitle className="text-base font-bold flex items-center">
                <Sparkles className="h-4 w-4 mr-2 text-purple-600" />
                Test AI Sales Response &amp; Escalation Guardrails
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-2">
                <Input value={testBusiness} onChange={(e) => setTestBusiness(e.target.value)} placeholder="Business name" className="h-8 text-xs" />
                <Input value={testCategory} onChange={(e) => setTestCategory(e.target.value)} placeholder="Category" className="h-8 text-xs" />
                <select
                  value={testChannel}
                  onChange={(e) => setTestChannel(e.target.value)}
                  className="h-8 rounded border border-input bg-background px-2 text-xs"
                >
                  <option value="WHATSAPP">WHATSAPP</option>
                  <option value="EMAIL">EMAIL</option>
                  <option value="VOICE_CALL">VOICE_CALL</option>
                </select>
              </div>
              <Textarea
                value={testMsg}
                onChange={(e) => setTestMsg(e.target.value)}
                placeholder="Simulate a prospect message..."
                className="min-h-[75px] text-xs"
              />
              <Button
                size="sm"
                disabled={testReplyMutation.isPending}
                onClick={() =>
                  testReplyMutation.mutate({
                    message: testMsg,
                    channel: testChannel,
                    businessName: testBusiness,
                    category: testCategory,
                  })
                }
              >
                {testReplyMutation.isPending ? 'Generating...' : 'Run Grounded AI Reply'}
              </Button>

              {testResult && (
                <div className="p-4 rounded-lg border bg-muted/20 space-y-2">
                  <div className="flex items-center space-x-2">
                    <Badge variant="info">Intent: {testResult.intent}</Badge>
                    <Badge variant={testResult.guardrails?.valid ? 'success' : 'destructive'}>
                      <ShieldCheck className="h-3 w-3 mr-1" />
                      {testResult.guardrails?.valid ? 'Pricing Guardrails Passed' : 'Price Floor Triggered'}
                    </Badge>
                    {testResult.escalation?.needsEscalation && (
                      <Badge variant="warning">
                        <AlertTriangle className="h-3 w-3 mr-1" />
                        Escalates: {(testResult.escalation.reasons || []).join(', ')}
                      </Badge>
                    )}
                  </div>
                  <p className="whitespace-pre-line bg-card p-3 rounded border leading-relaxed">
                    {testResult.replyText}
                  </p>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* Tab 3: Follow-Up Manager */}
        <TabsContent value="followups" className="pt-4">
          <Card className="shadow-sm">
            <CardHeader>
              <CardTitle className="text-base font-bold flex items-center">
                <Clock className="h-4 w-4 mr-2 text-primary" />
                Automated Follow-Up Queue (Delay: {followUpsData?.rules?.delayDays || 3}d · Max Attempts: {followUpsData?.rules?.maxAttempts || 3})
              </CardTitle>
              <CardDescription className="text-xs">
                Follow-ups cancel automatically when a prospect replies, opts out, or a human operator takes over.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {isFupLoading ? (
                <LoadingState message="Loading scheduled follow-ups..." />
              ) : (followUpsData?.items || []).length === 0 ? (
                <div className="p-6 text-center text-muted-foreground">No follow-up tasks scheduled yet.</div>
              ) : (
                followUpsData.items.map((t: any) => (
                  <div key={t.id} className="p-3 rounded-lg border flex items-center justify-between">
                    <div className="space-y-0.5">
                      <div className="font-bold flex items-center space-x-2">
                        <span>{t.leadName}</span>
                        <Badge variant="outline">{t.channel}</Badge>
                        <span>Attempt #{t.attemptNumber}</span>
                        <StatusBadge status={t.status} />
                      </div>
                      <div className="text-[11px] text-muted-foreground font-mono">
                        Scheduled: {formatDate(t.scheduledAt)} {t.outcome ? `· ${t.outcome}` : ''}
                      </div>
                    </div>
                    {t.status === 'PENDING' && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => cancelFollowUpMutation.mutate(t.leadId)}
                        className="text-destructive text-xs h-7"
                      >
                        <Ban className="h-3.5 w-3.5 mr-1" /> Stop
                      </Button>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
