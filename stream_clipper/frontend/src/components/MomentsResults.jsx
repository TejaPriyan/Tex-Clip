import React, { useMemo, useState } from 'react';
import { motion } from 'motion/react';
import {
  Play,
  SlidersHorizontal,
  Download,
  Clock,
  Sparkles,
  Plus,
  Archive,
} from 'lucide-react';
import { cleanClipTitle } from '../constants';
import { apiUrl } from '../utils/api';

export function MomentsResults({
  jobId,
  sessionTitle,
  clips = [],
  canReedit = true,
  isDone = true,
  cacheBusters = {},
  onPreview,
  onEdit,
  onNewVideo,
}) {
  const [sortBy, setSortBy] = useState('viral');

  const sortedClips = useMemo(() => {
    const list = [...clips];
    if (sortBy === 'viral') {
      list.sort((a, b) => (b.score || 0) - (a.score || 0));
    } else {
      list.sort((a, b) => (a.source_start || 0) - (b.source_start || 0));
    }
    return list;
  }, [clips, sortBy]);

  if (!clips.length) return null;

  return (
    <div className="wrap" style={{ paddingBottom: 56 }}>
      <div className="section-bar">
        <div style={{ minWidth: 0 }}>
          <h1 className="section-title">Best Moments</h1>
          <p className="section-sub">
            {sessionTitle} &middot; {clips.length}{' '}
            {clips.length === 1 ? 'clip' : 'clips'} ready
          </p>
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 9 }}>
          <select
            id="sort-clips"
            name="sortClips"
            aria-label="Sort clips"
            className="select"
            style={{ width: 'auto', padding: '8px 12px', fontSize: 13 }}
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
          >
            <option value="viral">Sort: Best First</option>
            <option value="time">Sort: Timeline Order</option>
          </select>

          <button type="button" className="btn-secondary" onClick={onNewVideo}>
            <Plus size={14.5} />
            <span>New Video</span>
          </button>

          {isDone && jobId && (
            <a
              href={apiUrl(`/files/${jobId}/all_clips.zip?dl=1`)}
              download
              className="btn-primary"
              style={{ padding: '9px 16px', fontSize: 13.5 }}
            >
              <Archive size={14.5} />
              <span>Download All</span>
            </a>
          )}
        </div>
      </div>

      <div className="clips-grid">
        {sortedClips.map((clip, idx) => {
          const bust = cacheBusters[clip.file] ? `?v=${cacheBusters[clip.file]}` : '';
          const videoSrc = apiUrl(`/files/${jobId}/${clip.file}${bust}`);
          const thumbSrc = clip.thumb ? apiUrl(`/files/${jobId}/${clip.thumb}${bust}`) : '';
          const title = cleanClipTitle(clip, idx);
          const timeRange = clip.source_end_time
            ? `${clip.source_time} – ${clip.source_end_time}`
            : clip.source_time;

          return (
            <motion.article
              key={`${jobId}-${clip.file}`}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{
                duration: 0.28,
                delay: Math.min(idx * 0.04, 0.22),
                ease: [0.16, 1, 0.3, 1],
              }}
              className="clip-card"
            >
              {/* Video Poster Preview */}
              <div
                className="clip-media"
                role="button"
                tabIndex={0}
                aria-label={`Preview ${title}`}
                onClick={() => onPreview(clip, idx)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onPreview(clip, idx);
                  }
                }}
              >
                {thumbSrc ? (
                  <img src={thumbSrc} alt={title} loading="lazy" />
                ) : (
                  <video src={videoSrc} preload="metadata" muted playsInline />
                )}

                <span className="badge-tl">{Math.round(clip.length || 0)}s</span>

                {typeof clip.viral_rating === 'number' && (
                  <span className="badge-score" title="Estimated viral potential">
                    <Sparkles size={11.5} />
                    {clip.viral_rating.toFixed(1)}/10
                  </span>
                )}

                <div className="clip-play-overlay">
                  <span className="play-circle">
                    <Play size={20} fill="#ffffff" style={{ marginLeft: 2 }} />
                  </span>
                </div>
              </div>

              {/* Clean Metadata & Actions */}
              <div className="clip-body">
                <h2 className="clip-title">{title}</h2>

                <div className="clip-times">
                  <Clock size={12} />
                  <span>{timeRange}</span>
                  <span>&middot;</span>
                  <span>{clip.length}s</span>
                </div>

                <p className="clip-why">
                  {clip.why_interesting ||
                    'Engaging moment detected with strong energy and pacing.'}
                </p>

                <div className="clip-actions">
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ padding: '8px 10px', fontSize: 13 }}
                    onClick={() => onPreview(clip, idx)}
                  >
                    <Play size={13.5} />
                    <span>Preview</span>
                  </button>

                  {canReedit ? (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ padding: '8px 10px', fontSize: 13 }}
                      onClick={() => onEdit(clip)}
                    >
                      <SlidersHorizontal size={13.5} />
                      <span>Edit</span>
                    </button>
                  ) : (
                    <span />
                  )}

                  <a
                    href={apiUrl(`/files/${jobId}/${clip.file}?dl=1`)}
                    download
                    className="btn-primary"
                    style={{ padding: '8px 12px', fontSize: 13 }}
                    title="Download MP4"
                  >
                    <Download size={14} />
                  </a>
                </div>
              </div>
            </motion.article>
          );
        })}
      </div>
    </div>
  );
}
