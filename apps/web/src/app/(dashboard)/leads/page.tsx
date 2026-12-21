'use client';

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';
import {
  DataTable,
  Column,
  Button,
  Input,
  Textarea,
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
  StatusBadge,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  Card,
  formatDate,
  formatCurrency,
} from '@shaliach/ui';
import { useRouter } from 'next/navigation';
import {
  Search,
  Download,
  Filter,
  Eye,
  ShieldBan,
  CheckCircle,
  X,
  Building,
  Mail,
  Globe,
  MapPin,
  Sparkles,
  Loader2,
  Check,
  Send,
  Phone,
  Target,
  Activity,
} from 'lucide-react';

export default function LeadsPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [validationFilter, setValidationFilter] = useState('ALL');
  const [crmFilter, setCrmFilter] = useState('ALL');
  const [priorityFilter, setPriorityFilter] = useState('ALL');
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);
  const [selectedLead, setSelectedLead] = useState<any | null>(null);

  // Free Lead Discovery Modal State
  const [isDiscoverModalOpen, setIsDiscoverModalOpen] = useState(false);
  const [discoverNiche, setDiscoverNiche] = useState('restaurants and premium dining');
  const [discoverLocation, setDiscoverLocation] = useState('Victoria Island, Lagos, Nigeria');
  const [discoverKeyword, setDiscoverKeyword] = useState('');
  const [discoverBusinessName, setDiscoverBusinessName] = useState('');
  const [discoverLimit, setDiscoverLimit] = useState(20);
  const [discoverResult, setDiscoverResult] = useState<any | null>(null);

  const { data: targetingConfig } = useQuery({
    queryKey: ['settings-targeting'],
    queryFn: () => apiFetch('/api/settings/targeting'),
    staleTime: 60000,
  });

  const queryParams = new URLSearchParams();
  if (search) queryParams.set('search', search);
  if (validationFilter !== 'ALL') queryParams.set('validationStatus', validationFilter);
  if (crmFilter !== 'ALL') queryParams.set('crmStatus', crmFilter);
  if (priorityFilter !== 'ALL') queryParams.set('priority', priorityFilter);
  if (cursor) queryParams.set('cursor', cursor);
  queryParams.set('limit', '25');

  const { data, isLoading, refetch } = useQuery({
    queryKey: ['leads', queryParams.toString()],
    queryFn: () => apiFetch(`/api/leads?${queryParams.toString()}`),
  });

  const updateLeadMutation = useMutation({
    mutationFn: ({ id, updates }: { id: string; updates: any }) =>
      apiFetch(`/api/leads/${id}`, {
        method: 'PUT',
        body: JSON.stringify(updates),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['leads'] });
      if (selectedLead) {
        setSelectedLead((prev: any) => ({ ...prev }));
      }
    },
  });

  const discoverMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/leads/discover', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res: any) => {
      setDiscoverResult(res);
      queryClient.invalidateQueries({ queryKey: ['leads'] });
      refetch();
    },
    onError: (err: any) => {
      alert(`Discovery failed: ${err.message}`);
    },
  });

  const [selectedLeadIds, setSelectedLeadIds] = useState<string[]>([]);
  const [isCampaignModalOpen, setIsCampaignModalOpen] = useState(false);
  const [campaignName, setCampaignName] = useState('');
  const [campaignMode, setCampaignMode] = useState<'AI_GENERATED' | 'MANUAL_TEMPLATE'>('AI_GENERATED');
  const [campaignDailyLimit, setCampaignDailyLimit] = useState(50);
  const [promptGuidelines, setPromptGuidelines] = useState(
    'Focus on web development, speed optimization, and mobile-responsive conversion for local service businesses.'
  );
  const [templateSubject, setTemplateSubject] = useState('Quick question regarding {{business_name}}');
  const [templateBodyText, setTemplateBodyText] = useState(
    'Hi {{first_name}},\n\nI noticed {{business_name}} has great reviews in {{city}}. I help businesses modernize their websites to convert more local visitors.\n\nBest,\nJoshua Caleb'
  );

  const createCampaignMutation = useMutation({
    mutationFn: (body: any) =>
      apiFetch('/api/campaigns', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: (res: any) => {
      alert(`Campaign "${res.name}" successfully created with ${res._count?.recipients || selectedLeadIds.length} fresh leads!`);
      setSelectedLeadIds([]);
      setIsCampaignModalOpen(false);
      setCampaignName('');
      router.push('/campaigns');
    },
    onError: (err: any) => {
      alert(`Failed to create campaign: ${err.message}`);
    },
  });

  const handleCreateCampaignFromSelected = () => {
    if (!campaignName.trim()) return;
    createCampaignMutation.mutate({
      name: campaignName,
      mode: campaignMode,
      dailySendLimit: campaignDailyLimit,
      leadIds: selectedLeadIds.length > 0 ? selectedLeadIds : undefined,
      promptGuidelines: campaignMode === 'AI_GENERATED' ? promptGuidelines : undefined,
      templateSubject: campaignMode === 'MANUAL_TEMPLATE' ? templateSubject : undefined,
      templateBodyText: campaignMode === 'MANUAL_TEMPLATE' ? templateBodyText : undefined,
      templateBodyHtml: campaignMode === 'MANUAL_TEMPLATE' ? `<p>${templateBodyText.replace(/\n/g, '<br/>')}</p>` : undefined,
    });
  };

  const researchLeadMutation = useMutation({
    mutationFn: (leadId: string) =>
      apiFetch(`/api/leads/${leadId}/research`, {
        method: 'POST',
      }),
    onSuccess: (updated: any) => {
      setSelectedLead(updated);
      queryClient.invalidateQueries({ queryKey: ['leads'] });
    },
    onError: (err: any) => {
      alert(`Website research failed: ${err.message}`);
    },
  });

  const handleStartDiscovery = () => {
    setDiscoverResult(null);
    discoverMutation.mutate({
      niche: discoverNiche,
      location: discoverLocation,
      keyword: discoverKeyword.trim() || undefined,
      businessName: discoverBusinessName.trim() || undefined,
      limit: Number(discoverLimit) || 20,
      saveToDb: true,
    });
  };

  const allCurrentPageSelected =
    (data?.items?.length ?? 0) > 0 &&
    data?.items?.every((item: any) => selectedLeadIds.includes(item.id));

  const columns: Column<any>[] = [
    {
      header: (
        <input
          type="checkbox"
          className="rounded border-input h-4 w-4 text-primary focus:ring-primary cursor-pointer accent-primary"
          checked={!!allCurrentPageSelected}
          onChange={(e) => {
            if (e.target.checked) {
              const currentIds = (data?.items || []).map((item: any) => item.id);
              setSelectedLeadIds((prev) => Array.from(new Set([...prev, ...currentIds])));
            } else {
              const currentIds = new Set((data?.items || []).map((item: any) => item.id));
              setSelectedLeadIds((prev) => prev.filter((id) => !currentIds.has(id)));
            }
          }}
          aria-label="Select all leads"
        />
      ),
      className: 'w-10 px-2 text-center',
      cell: (lead) => (
        <div onClick={(e) => e.stopPropagation()} className="flex items-center justify-center">
          <input
            type="checkbox"
            className="rounded border-input h-4 w-4 text-primary focus:ring-primary cursor-pointer accent-primary"
            checked={selectedLeadIds.includes(lead.id)}
            onChange={(e) => {
              if (e.target.checked) {
                setSelectedLeadIds((prev) => [...prev, lead.id]);
              } else {
                setSelectedLeadIds((prev) => prev.filter((id) => id !== lead.id));
              }
            }}
            aria-label={`Select ${lead.businessName}`}
          />
        </div>
      ),
    },
    {
      header: 'Business Name',
      cell: (lead) => (
        <div>
          <div className="font-semibold text-foreground text-xs">{lead.businessName}</div>
          {lead.website && (
            <a
              href={lead.website.startsWith('http') ? lead.website : `https://${lead.website}`}
              target="_blank"
              rel="noreferrer"
              className="text-[11px] text-primary hover:underline block truncate max-w-[180px]"
            >
              {lead.website.replace(/^https?:\/\//, '')}
            </a>
          )}
        </div>
      ),
    },
    {
      header: 'Contact Channels',
      cell: (lead) => (
        <div className="space-y-0.5">
          {lead.email ? (
            <div className="text-xs font-mono truncate max-w-[190px]">{lead.email}</div>
          ) : (
            <div className="text-[11px] text-muted-foreground italic">No email listed</div>
          )}
          {(lead.whatsappNumber || lead.phone) && (
            <div className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400">
              {lead.whatsappNumber ? `WA: ${lead.whatsappNumber}` : lead.phone}
            </div>
          )}
          {lead.firstName && (
            <div className="text-[11px] text-muted-foreground">{lead.firstName}</div>
          )}
        </div>
      ),
    },
    {
      header: 'Location / Category',
      cell: (lead) => (
        <div className="text-xs">
          <div>{[lead.city, lead.country].filter(Boolean).join(', ') || '-'}</div>
          <div className="text-[11px] text-muted-foreground">{lead.category || 'General'}</div>
        </div>
      ),
    },
    {
      header: 'AI Score',
      cell: (lead) => (
        <div className="flex items-center space-x-1.5">
          <span className="font-bold text-xs font-mono">
            {lead.leadScore !== null && lead.leadScore !== undefined ? `${lead.leadScore}/100` : '—'}
          </span>
          {lead.priority && <StatusBadge status={lead.priority} />}
        </div>
      ),
    },
    {
      header: 'CRM Stage',
      cell: (lead) => <StatusBadge status={lead.crmStatus} />,
    },
    {
      header: 'Actions',
      cell: (lead) => (
        <Button
          variant="ghost"
          size="sm"
          onClick={(e) => {
            e.stopPropagation();
            setSelectedLead(lead);
          }}
          className="h-7 text-xs"
        >
          <Eye className="h-3.5 w-3.5 mr-1" />
          View
        </Button>
      ),
    },
  ];

  const handleNextPage = () => {
    if (data?.nextCursor) {
      if (cursor) setCursorHistory((prev) => [...prev, cursor]);
      setCursor(data.nextCursor);
    }
  };

  const handlePrevPage = () => {
    const prevHistory = [...cursorHistory];
    const prevCursor = prevHistory.pop();
    setCursorHistory(prevHistory);
    setCursor(prevCursor);
  };

  const handleExportCsv = () => {
    window.location.href = `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:3001'}/api/leads/export?${queryParams.toString()}`;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            Lead Intelligence
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Manage, filter, and inspect verified prospect business records.
          </p>
        </div>
        <div className="flex items-center space-x-2">
          <Button size="sm" onClick={() => setIsDiscoverModalOpen(true)} className="bg-primary text-primary-foreground font-medium shadow-sm">
            <Sparkles className="h-4 w-4 mr-1.5 text-amber-300" />
            Find Leads (Free)
          </Button>
          <Button variant="outline" size="sm" onClick={handleExportCsv}>
            <Download className="h-4 w-4 mr-1.5" />
            Export Cleaned CSV
          </Button>
        </div>
      </div>

      {/* Filter Bar */}
      <Card className="p-4 shadow-sm space-y-3">
        <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-5">
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              type="text"
              placeholder="Search business, email, phone, city..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setCursor(undefined);
              }}
              className="pl-9 h-9 text-xs"
            />
          </div>

          <div>
            <select
              value={priorityFilter}
              onChange={(e) => {
                setPriorityFilter(e.target.value);
                setCursor(undefined);
              }}
              className="w-full h-9 rounded-md border border-input bg-background px-3 py-1 text-xs shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="ALL">All Priorities</option>
              <option value="HIGH">HIGH Priority (70+)</option>
              <option value="MEDIUM">MEDIUM Priority (45-69)</option>
              <option value="LOW">LOW Priority (&lt;45)</option>
              <option value="NOT_ELIGIBLE">NOT ELIGIBLE</option>
            </select>
          </div>

          <div>
            <select
              value={validationFilter}
              onChange={(e) => {
                setValidationFilter(e.target.value);
                setCursor(undefined);
              }}
              className="w-full h-9 rounded-md border border-input bg-background px-3 py-1 text-xs shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="ALL">All Validation Statuses</option>
              <option value="VALID">VALID Only</option>
              <option value="RISKY">RISKY</option>
              <option value="INVALID">INVALID</option>
              <option value="SUPPRESSED">SUPPRESSED</option>
              <option value="UNKNOWN">PHONE / UNVERIFIED EMAIL</option>
            </select>
          </div>

          <div>
            <select
              value={crmFilter}
              onChange={(e) => {
                setCrmFilter(e.target.value);
                setCursor(undefined);
              }}
              className="w-full h-9 rounded-md border border-input bg-background px-3 py-1 text-xs shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="ALL">All CRM Stages</option>
              <option value="IMPORTED">IMPORTED</option>
              <option value="RESEARCHED">RESEARCHED</option>
              <option value="QUALIFIED">QUALIFIED</option>
              <option value="OUTREACH_ELIGIBLE">OUTREACH ELIGIBLE</option>
              <option value="VALIDATED">VALIDATED</option>
              <option value="CONTACTED">CONTACTED</option>
              <option value="REPLIED">REPLIED</option>
              <option value="INTERESTED">INTERESTED</option>
              <option value="NEGOTIATION">NEGOTIATION</option>
              <option value="WON">WON</option>
              <option value="LOST">LOST</option>
            </select>
          </div>

          {(search || validationFilter !== 'ALL' || crmFilter !== 'ALL' || priorityFilter !== 'ALL') && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearch('');
                setValidationFilter('ALL');
                setCrmFilter('ALL');
                setPriorityFilter('ALL');
                setCursor(undefined);
              }}
              className="h-9 text-xs text-muted-foreground"
            >
              <X className="h-4 w-4 mr-1" /> Clear Filters
            </Button>
          )}
        </div>
      </Card>

      {/* Lead Selection Action Bar */}
      {selectedLeadIds.length > 0 && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 bg-primary/10 border border-primary/25 rounded-xl shadow-sm text-xs">
          <div className="flex items-center space-x-2">
            <CheckCircle className="h-4 w-4 text-primary shrink-0" />
            <span className="font-semibold text-foreground">
              {selectedLeadIds.length} lead{selectedLeadIds.length > 1 ? 's' : ''} selected
            </span>
            <span className="text-muted-foreground hidden sm:inline">
              · Strict safety: already-contacted leads are automatically excluded from campaigns
            </span>
          </div>
          <div className="flex items-center space-x-2">
            <Button
              size="sm"
              onClick={() => {
                setCampaignName(`Target Outreach — ${selectedLeadIds.length} Leads`);
                setIsCampaignModalOpen(true);
              }}
              className="bg-primary text-primary-foreground font-semibold h-8 text-xs shadow-sm"
            >
              <Send className="h-3.5 w-3.5 mr-1.5" />
              Create Campaign for Selected ({selectedLeadIds.length})
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setSelectedLeadIds([])}
              className="h-8 text-xs"
            >
              Clear Selection
            </Button>
          </div>
        </div>
      )}

      {/* Data Table */}
      <DataTable
        columns={columns}
        data={data?.items || []}
        isLoading={isLoading}
        onRowClick={(lead) => setSelectedLead(lead)}
        emptyTitle="No leads match your filter"
        emptyDescription="Try broadening your search query or uploading a new CSV lead list."
        pagination={{
          totalCount: data?.totalCount,
          hasNextPage: data?.hasMore,
          hasPreviousPage: cursorHistory.length > 0 || !!cursor,
          onNextPage: handleNextPage,
          onPreviousPage: handlePrevPage,
        }}
      />

      {/* Lead Detail Modal */}
      {selectedLead && (
        <Dialog open={!!selectedLead} onOpenChange={() => setSelectedLead(null)}>
          <DialogContent className="max-w-2xl">
            <DialogHeader>
              <div className="flex items-center justify-between pr-6">
                <div>
                  <DialogTitle className="text-lg font-bold">
                    {selectedLead.businessName}
                  </DialogTitle>
                  <DialogDescription className="text-xs">
                    Lead ID: #{selectedLead.id}
                  </DialogDescription>
                </div>
                <div className="flex space-x-2">
                  <StatusBadge status={selectedLead.validationStatus} />
                  <StatusBadge status={selectedLead.crmStatus} />
                </div>
              </div>
            </DialogHeader>

            <div className="grid grid-cols-2 gap-4 py-4 text-xs max-h-[68vh] overflow-y-auto pr-1">
              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <Mail className="h-3.5 w-3.5 mr-1" /> Email Address
                </span>
                <p className="font-mono text-foreground font-medium">{selectedLead.email || 'Not listed'}</p>
              </div>

              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <Phone className="h-3.5 w-3.5 mr-1" /> Phone / WhatsApp
                </span>
                <p className="font-mono text-foreground font-medium">
                  {selectedLead.whatsappNumber
                    ? `WA: ${selectedLead.whatsappNumber}${selectedLead.phone ? ` · Tel: ${selectedLead.phone}` : ''}`
                    : selectedLead.phone || 'Not listed'}
                </p>
              </div>

              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <Globe className="h-3.5 w-3.5 mr-1" /> Website ({selectedLead.websiteStatus || 'UNKNOWN'})
                </span>
                <p className="text-foreground font-medium">
                  {selectedLead.website ? (
                    <a
                      href={selectedLead.website.startsWith('http') ? selectedLead.website : `https://${selectedLead.website}`}
                      target="_blank"
                      rel="noreferrer"
                      className="text-primary underline break-all"
                    >
                      {selectedLead.website}
                    </a>
                  ) : (
                    'No website listed'
                  )}
                </p>
              </div>

              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <MapPin className="h-3.5 w-3.5 mr-1" /> Location
                </span>
                <p className="text-foreground">
                  {[selectedLead.address, selectedLead.city, selectedLead.state, selectedLead.country]
                    .filter(Boolean)
                    .join(', ') || 'N/A'}
                </p>
              </div>

              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <Building className="h-3.5 w-3.5 mr-1" /> Category / Industry
                </span>
                <p className="text-foreground">{selectedLead.category || 'General Business'}</p>
              </div>

              <div className="space-y-1">
                <span className="font-semibold text-muted-foreground flex items-center">
                  <Target className="h-3.5 w-3.5 mr-1" /> Opportunity Score
                </span>
                <div className="flex items-center space-x-2">
                  <span className="font-bold text-sm font-mono">
                    {selectedLead.leadScore !== null && selectedLead.leadScore !== undefined
                      ? `${selectedLead.leadScore} / 100`
                      : 'Not scored yet'}
                  </span>
                  {selectedLead.priority && <StatusBadge status={selectedLead.priority} />}
                </div>
              </div>

              {/* Explainable Score Breakdown */}
              {selectedLead.scoreBreakdown && (
                <div className="col-span-2 space-y-2 border-t pt-3">
                  <span className="font-semibold text-muted-foreground flex items-center">
                    <Activity className="h-3.5 w-3.5 mr-1" /> Explainable Score Breakdown
                  </span>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {[
                      { key: 'digitalOpportunity', label: 'Digital Improvement Opportunity (30%)' },
                      { key: 'businessFit', label: 'Business Fit (25%)' },
                      { key: 'commercialPotential', label: 'Commercial Potential (25%)' },
                      { key: 'contactability', label: 'Contactability & Eligibility (20%)' },
                    ].map(({ key, label }) => {
                      const bucket = selectedLead.scoreBreakdown?.[key];
                      if (!bucket) return null;
                      return (
                        <div key={key} className="p-2.5 rounded-lg border bg-muted/30 space-y-1">
                          <div className="flex items-center justify-between font-semibold text-foreground">
                            <span>{label}</span>
                            <span className="font-mono text-primary">
                              {bucket.score}/{bucket.max}
                            </span>
                          </div>
                          <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-muted-foreground">
                            {(bucket.reasons || []).map((r: string, i: number) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Live Website Research Findings */}
              {selectedLead.researchSummary && (
                <div className="col-span-2 space-y-2 border-t pt-3">
                  <span className="font-semibold text-muted-foreground">Website Audit &amp; Opportunities Detected</span>
                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                    <span className={`px-2 py-0.5 rounded border ${selectedLead.researchSummary.isHttps ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : 'bg-rose-500/10 text-rose-700 border-rose-500/30'}`}>
                      {selectedLead.researchSummary.isHttps ? 'HTTPS OK' : 'No HTTPS'}
                    </span>
                    <span className={`px-2 py-0.5 rounded border ${selectedLead.researchSummary.hasMobileViewport ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : 'bg-amber-500/10 text-amber-700 border-amber-500/30'}`}>
                      {selectedLead.researchSummary.hasMobileViewport ? 'Mobile Viewport OK' : 'Missing Mobile Viewport'}
                    </span>
                    <span className={`px-2 py-0.5 rounded border ${selectedLead.researchSummary.hasBooking ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : 'bg-muted text-muted-foreground'}`}>
                      {selectedLead.researchSummary.hasBooking ? 'Booking Detected' : 'No Online Booking'}
                    </span>
                    <span className={`px-2 py-0.5 rounded border ${selectedLead.researchSummary.hasEnquiryForm ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : 'bg-muted text-muted-foreground'}`}>
                      {selectedLead.researchSummary.hasEnquiryForm ? 'Enquiry Form Detected' : 'No Enquiry Form'}
                    </span>
                    <span className={`px-2 py-0.5 rounded border ${selectedLead.researchSummary.hasPayment || selectedLead.researchSummary.hasOnlineOrdering ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : 'bg-muted text-muted-foreground'}`}>
                      {selectedLead.researchSummary.hasPayment || selectedLead.researchSummary.hasOnlineOrdering ? 'Payments/Ordering OK' : 'No Online Checkout'}
                    </span>
                  </div>
                  {(selectedLead.researchSummary.opportunitiesDetected || []).length > 0 && (
                    <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-foreground bg-muted/40 p-2.5 rounded-md">
                      {selectedLead.researchSummary.opportunitiesDetected.map((opp: string, idx: number) => (
                        <li key={idx}>{opp}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              <div className="col-span-2 space-y-1 border-t pt-3">
                <span className="font-semibold text-muted-foreground">Notes &amp; Context</span>
                <p className="text-foreground bg-muted/40 p-2.5 rounded-md min-h-[50px]">
                  {selectedLead.notes || 'No notes provided for this lead.'}
                </p>
              </div>
            </div>

            <DialogFooter className="flex justify-between sm:justify-between border-t pt-3">
              <div className="flex items-center space-x-2">
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    apiFetch('/api/leads/bulk', {
                      method: 'POST',
                      body: JSON.stringify({
                        leadIds: [selectedLead.id],
                        action: 'SUPPRESS',
                        suppressionReason: 'MANUAL_LEAD_VIEW_SUPPRESSION',
                      }),
                    }).then(() => {
                      refetch();
                      setSelectedLead(null);
                    });
                  }}
                >
                  <ShieldBan className="h-4 w-4 mr-1.5" />
                  Suppress
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={researchLeadMutation.isPending}
                  onClick={() => researchLeadMutation.mutate(selectedLead.id)}
                >
                  {researchLeadMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5 mr-1.5 text-primary" />
                  )}
                  Research &amp; Re-Score
                </Button>
              </div>
              <Button variant="outline" size="sm" onClick={() => setSelectedLead(null)}>
                Close
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}

      {/* Free Lead Discovery Modal */}
      <Dialog open={isDiscoverModalOpen} onOpenChange={setIsDiscoverModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center text-lg font-bold">
              <Sparkles className="h-5 w-5 mr-2 text-primary" />
              Autonomous Lead Discovery ($0.00)
            </DialogTitle>
            <DialogDescription className="text-xs">
              Search open business registries and deeply crawl company websites to extract verified emails and owner names with zero subscriptions.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-2">
            <div>
              <label className="text-xs font-semibold text-foreground block mb-1">
                Target Business Category
              </label>
              <Input
                value={discoverNiche}
                onChange={(e) => setDiscoverNiche(e.target.value)}
                list="configured-categories"
                placeholder="e.g. restaurants and premium dining, hotels, real estate"
                className="text-xs"
                disabled={discoverMutation.isPending}
              />
              <datalist id="configured-categories">
                {(targetingConfig?.categories || []).map((c: string) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground block mb-1">
                Target Market (Country / City / District)
              </label>
              <Input
                value={discoverLocation}
                onChange={(e) => setDiscoverLocation(e.target.value)}
                list="configured-markets"
                placeholder="e.g. Victoria Island, Lagos, Nigeria or Austin, TX"
                className="text-xs"
                disabled={discoverMutation.isPending}
              />
              <datalist id="configured-markets">
                {(targetingConfig?.markets || []).map((m: any) => (
                  <option key={m.label} value={m.label} />
                ))}
              </datalist>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="text-xs font-semibold text-foreground block mb-1">
                  Keyword (Optional)
                </label>
                <Input
                  value={discoverKeyword}
                  onChange={(e) => setDiscoverKeyword(e.target.value)}
                  placeholder="e.g. fine dining, rooftop"
                  className="text-xs"
                  disabled={discoverMutation.isPending}
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-foreground block mb-1">
                  Business Name (Optional)
                </label>
                <Input
                  value={discoverBusinessName}
                  onChange={(e) => setDiscoverBusinessName(e.target.value)}
                  placeholder="Specific business"
                  className="text-xs"
                  disabled={discoverMutation.isPending}
                />
              </div>
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground block mb-1">
                Max Leads to Research &amp; Score
              </label>
              <Input
                type="number"
                min={5}
                max={100}
                value={discoverLimit}
                onChange={(e) => setDiscoverLimit(Number(e.target.value))}
                className="text-xs"
                disabled={discoverMutation.isPending}
              />
            </div>

            {discoverMutation.isPending && (
              <div className="p-4 rounded-xl border bg-muted/40 text-center space-y-2">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-primary" />
                <div className="text-xs font-semibold text-foreground">
                  Searching open registries & crawling websites...
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Deeply inspecting contact pages and extracting verified emails. This takes 10–25 seconds.
                </div>
              </div>
            )}

            {discoverResult && (
              <div className="p-4 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-950 dark:text-emerald-100 space-y-3">
                <div className="flex items-center text-xs font-bold text-emerald-600 dark:text-emerald-400">
                  <Check className="h-4 w-4 mr-1.5" />
                  Extraction Complete!
                </div>
                <div className="text-xs">
                  Found <strong>{discoverResult.totalFound}</strong> verified businesses.
                  {discoverResult.savedToDatabase > 0 && (
                    <span> <strong>{discoverResult.savedToDatabase}</strong> new leads were added directly to your database!</span>
                  )}
                </div>
                {discoverResult.savedToDatabase > 0 && (
                  <Button
                    size="sm"
                    onClick={() => {
                      setIsDiscoverModalOpen(false);
                      setCampaignName(`${discoverNiche} Outreach — ${discoverLocation}`);
                      setCrmFilter('IMPORTED');
                      setSearch(discoverNiche);
                      setIsCampaignModalOpen(true);
                    }}
                    className="w-full bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs h-8 shadow-sm"
                  >
                    <Send className="h-3.5 w-3.5 mr-1.5" />
                    Launch Outreach Campaign for These {discoverResult.savedToDatabase} Leads
                  </Button>
                )}
              </div>
            )}
          </div>

          <DialogFooter className="flex justify-between sm:justify-between border-t pt-3">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setIsDiscoverModalOpen(false);
                setDiscoverResult(null);
              }}
              disabled={discoverMutation.isPending}
            >
              Close
            </Button>
            <Button
              size="sm"
              onClick={handleStartDiscovery}
              disabled={discoverMutation.isPending || !discoverNiche.trim() || !discoverLocation.trim()}
              className="bg-primary text-primary-foreground font-semibold"
            >
              {discoverMutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                  Scraping Leads...
                </>
              ) : (
                <>
                  <Sparkles className="h-3.5 w-3.5 mr-1.5 text-amber-300" />
                  Find Leads Now
                </>
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Create Campaign Modal for Selected Leads */}
      <Dialog open={isCampaignModalOpen} onOpenChange={setIsCampaignModalOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold flex items-center">
              <Send className="h-5 w-5 mr-2 text-primary" />
              New Outreach Campaign
            </DialogTitle>
            <DialogDescription className="text-xs">
              {selectedLeadIds.length > 0 ? (
                <span>
                  Targeting <strong>{selectedLeadIds.length}</strong> selected fresh leads. Contacted leads are strictly excluded.
                </span>
              ) : (
                <span>Configure campaign parameters and AI personalization rules.</span>
              )}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-3 text-xs">
            <div className="space-y-1">
              <label className="font-semibold text-foreground">Campaign Name *</label>
              <Input
                value={campaignName}
                onChange={(e) => setCampaignName(e.target.value)}
                placeholder="e.g. Boston Plumbing Outreach — Batch 1"
                className="h-8 text-xs"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="font-semibold text-foreground">Campaign Mode</label>
                <select
                  value={campaignMode}
                  onChange={(e) => setCampaignMode(e.target.value as any)}
                  className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs"
                >
                  <option value="AI_GENERATED">Groq AI Personalized (Recommended)</option>
                  <option value="MANUAL_TEMPLATE">Manual Template Variables</option>
                </select>
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-foreground">Daily Send Limit</label>
                <Input
                  type="number"
                  value={campaignDailyLimit}
                  onChange={(e) => setCampaignDailyLimit(parseInt(e.target.value, 10))}
                  min={1}
                  max={2000}
                  className="h-8 text-xs"
                />
              </div>
            </div>

            {campaignMode === 'AI_GENERATED' ? (
              <div className="space-y-1 border-t pt-3">
                <label className="font-semibold text-foreground flex items-center">
                  <Sparkles className="h-3.5 w-3.5 mr-1.5 text-purple-600" />
                  Groq Personalization Guidelines
                </label>
                <p className="text-[11px] text-muted-foreground">
                  Give instructions on pitch focus, service specialties, or value proposition.
                </p>
                <Textarea
                  value={promptGuidelines}
                  onChange={(e) => setPromptGuidelines(e.target.value)}
                  className="min-h-[80px] text-xs mt-1"
                />
              </div>
            ) : (
              <div className="space-y-3 border-t pt-3">
                <div className="space-y-1">
                  <label className="font-semibold">Subject Template</label>
                  <Input
                    value={templateSubject}
                    onChange={(e) => setTemplateSubject(e.target.value)}
                    className="h-8 text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="font-semibold">Body Template</label>
                  <Textarea
                    value={templateBodyText}
                    onChange={(e) => setTemplateBodyText(e.target.value)}
                    className="min-h-[90px] text-xs"
                  />
                </div>
              </div>
            )}
          </div>

          <DialogFooter className="border-t pt-3">
            <Button variant="outline" size="sm" onClick={() => setIsCampaignModalOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={handleCreateCampaignFromSelected}
              disabled={!campaignName.trim() || createCampaignMutation.isPending}
              className="bg-primary text-primary-foreground font-semibold"
            >
              {createCampaignMutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                  Creating...
                </>
              ) : (
                'Create Campaign'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
