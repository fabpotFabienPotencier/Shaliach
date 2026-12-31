'use client';

import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';
import {
  StatCard,
  Card,
  CardHeader,
  CardTitle,
  CardContent,
  Table,
  TableHeader,
  TableRow,
  TableHead,
  TableBody,
  TableCell,
  LoadingState,
  formatCurrency,
} from '@shaliach/ui';
import {
  BarChart3,
  MailCheck,
  TrendingUp,
  MapPin,
  Building,
  Globe,
  MessageSquare,
  Users,
  DollarSign,
} from 'lucide-react';

export default function AnalyticsPage() {
  const { data: performance, isLoading: isPerfLoading } = useQuery({
    queryKey: ['analytics-performance'],
    queryFn: () => apiFetch('/api/analytics/performance'),
  });

  const { data: breakdowns, isLoading: isBreakdownsLoading } = useQuery({
    queryKey: ['analytics-breakdowns'],
    queryFn: () => apiFetch('/api/analytics/breakdowns'),
  });

  if (isPerfLoading || isBreakdownsLoading) {
    return <LoadingState message="Aggregating multi-channel analytics..." />;
  }

  const t = performance?.totals || {};
  const r = performance?.rates || {};

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground flex items-center">
          <BarChart3 className="h-6 w-6 mr-2 text-primary" />
          Sales &amp; Conversion Analytics
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Full funnel tracking across discovery, website research, outreach channels, and confirmed revenue.
        </p>
      </div>

      {/* Funnel & Revenue KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          title="Discovered / Researched"
          value={`${t.discovered || 0} / ${t.researched || 0}`}
          description={`${t.qualified || 0} qualified high/medium prospects`}
          icon={Users}
        />
        <StatCard
          title="Delivery & Reply Rate"
          value={`${r.deliveryRate || 0}% / ${r.replyRate || 0}%`}
          description={`${t.delivered || 0} delivered · ${t.replied || 0} replies`}
          icon={MailCheck}
        />
        <StatCard
          title="Deals Won & Conversion"
          value={`${t.dealsWon || 0} (${r.conversionRate || 0}%)`}
          description={`${t.interested || 0} interested · ${t.proposalsSent || 0} proposals sent`}
          icon={TrendingUp}
        />
        <StatCard
          title="Recorded Revenue"
          value={formatCurrency(t.revenue || 0)}
          description={`Estimated Pipeline: ${formatCurrency(t.estimatedOpportunityValue || 0)}`}
          icon={DollarSign}
        />
      </div>

      {/* Breakdown Grids */}
      <div className="grid gap-6 md:grid-cols-2">
        {/* Performance by Channel */}
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="text-base font-bold flex items-center">
              <MessageSquare className="h-4 w-4 mr-2 text-primary" />
              Performance by Channel
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Channel</TableHead>
                  <TableHead className="text-right">Attempts / Calls</TableHead>
                  <TableHead className="text-right">Replies / Completed</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(breakdowns?.channels || []).map((ch: any, i: number) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium text-xs">{ch.channel}</TableCell>
                    <TableCell className="text-right text-xs font-mono">{ch.attempts}</TableCell>
                    <TableCell className="text-right text-xs font-mono">{ch.responses}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        {/* Performance by Country */}
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="text-base font-bold flex items-center">
              <Globe className="h-4 w-4 mr-2 text-primary" />
              Performance by Country
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Country</TableHead>
                  <TableHead className="text-right">Prospects</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(breakdowns?.countries || []).map((c: any, i: number) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium text-xs">{c.country}</TableCell>
                    <TableCell className="text-right text-xs font-mono">{c.count}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        {/* Industry Category Breakdown */}
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="text-base font-bold flex items-center">
              <Building className="h-4 w-4 mr-2 text-primary" />
              Performance by Business Category
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Category</TableHead>
                  <TableHead className="text-right">Lead Count</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(breakdowns?.categories || []).map((c: any, i: number) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium text-xs">{c.category}</TableCell>
                    <TableCell className="text-right text-xs font-mono">{c.count}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        {/* Geographic Breakdown */}
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="text-base font-bold flex items-center">
              <MapPin className="h-4 w-4 mr-2 text-primary" />
              Performance by City
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>City</TableHead>
                  <TableHead className="text-right">Lead Count</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(breakdowns?.cities || []).map((c: any, i: number) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium text-xs">{c.location}</TableCell>
                    <TableCell className="text-right text-xs font-mono">{c.count}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
