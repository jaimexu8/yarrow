'use client';

import { use } from 'react';
import { BatchDetail } from '@/components/documents/BatchDetail';

export default function UploadBatchPage({
  params,
}: {
  params: Promise<{ batchId: string }>;
}) {
  // Next 15+ passes `params` as a Promise; this page is a client component,
  // so unwrap it with use() before rendering.
  const { batchId } = use(params);
  return <BatchDetail batchId={batchId} />;
}
