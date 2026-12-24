import React from 'react';
import { motion } from 'motion/react';
import { Check, Loader2, AlertCircle, ArrowLeft } from 'lucide-react';
import { ANALYSIS_STAGES } from '../constants';

export function AnalysisProgress({ jobState, sourcePreview, onBackToHome }) {
  if (!jobState) return null;

  const pct = Math.max(2, Math.min(100, Math.round(jobState.progress || 0)));
  const isError = jobState.state === 'error';
  const currentStageId = jobState.stage || 'reading';
  const activeIdx = Math.max(
    0,
    ANALYSIS_STAGES.findIndex((s) => s.id === currentStageId)
  );

  return (
    <div className="wrap">
      <motion.section
        className="progress-shell"
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
      >
        {/* Source Header */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 20 }}>
          {sourcePreview?.thumbnail && (
            <img
              src={sourcePreview.thumbnail}
              alt=""
              style={{
                width: 72,
                height: 44,
                borderRadius: 8,
                objectFit: 'cover',
                border: '1px solid var(--border)',
                flexShrink: 0,
              }}
            />
          )}
          <div style={{ minWidth: 0, flex: 1 }}>
            <div
              style={{
                fontFamily: 'var(--font-display)',
                fontWeight: 700,
                fontSize: 16.5,
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
              }}
            >
              {isError ? 'Unable to analyze video' : sourcePreview?.title || 'Analyzing your video'}
            </div>
            <div style={{ fontSize: 13, color: 'var(--ink-2)', marginTop: 2 }}>
              {isError
                ? 'Please check the link or try another video.'
                : jobState.stage_detail || 'Working on your highlights...'}
            </div>
          </div>
          {!isError && (
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: 14,
                fontWeight: 600,
                color: 'var(--accent)',
              }}
            >
              {pct}%
            </span>
          )}
        </div>

        {/* Progress Bar */}
        {!isError && (
          <div className="prog-bar">
            <motion.div
              className="prog-fill"
              animate={{ width: `${pct}%` }}
              transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
            />
          </div>
        )}

        {/* 5 Real Stages */}
        {!isError ? (
          <div className="stage-list" aria-live="polite">
            {ANALYSIS_STAGES.map((stage, idx) => {
              const status =
                jobState.state === 'done' || idx < activeIdx
                  ? 'done'
                  : idx === activeIdx
                  ? 'active'
                  : 'pending';
              return (
                <div key={stage.id} className={`stage-item ${status}`}>
                  <div className="stage-dot">
                    {status === 'done' ? (
                      <Check size={13} strokeWidth={2.5} />
                    ) : status === 'active' ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      idx + 1
                    )}
                  </div>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ fontWeight: 600, fontSize: 13.5 }}>{stage.label}</div>
                    <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>
                      {status === 'active' && jobState.stage_detail
                        ? jobState.stage_detail
                        : stage.desc}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div style={{ marginTop: 12 }}>
            <div className="inline-error" role="alert" style={{ alignItems: 'flex-start' }}>
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <span style={{ whiteSpace: 'pre-wrap' }}>{jobState.error || 'Something went wrong while processing this video.'}</span>
            </div>
            <div style={{ marginTop: 18 }}>
              <button type="button" className="btn-primary" onClick={onBackToHome}>
                <ArrowLeft size={15} />
                <span>Try Another Video</span>
              </button>
            </div>
          </div>
        )}
      </motion.section>
    </div>
  );
}
