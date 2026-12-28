import React, { useEffect, useRef, useState } from 'react';
import { ImageOff } from 'lucide-react';

interface ImageWithFallbackProps extends React.ImgHTMLAttributes<HTMLImageElement> {
  fallbackSrc?: string;
  fallbackLabel?: string;
  onRefreshSrc?: () => Promise<string | null>;
}

export function ImageWithFallback({
  src,
  alt,
  fallbackSrc,
  fallbackLabel,
  onRefreshSrc,
  className = '',
  ...rest
}: ImageWithFallbackProps) {
  const [currentSrc, setCurrentSrc] = useState(src);
  const [failed, setFailed] = useState(false);
  const refreshAttemptedRef = useRef(false);

  useEffect(() => {
    setCurrentSrc(src);
    setFailed(false);
    refreshAttemptedRef.current = false;
  }, [src]);

  if (failed || !currentSrc) {
    return (
      <div
        className={`flex flex-col items-center justify-center bg-neutral-100 text-neutral-400 dark:bg-neutral-800 dark:text-neutral-500 ${className}`}
        role="img"
        aria-label={alt}
      >
        <ImageOff className="h-6 w-6 opacity-60" />
        {fallbackLabel && (
          <span className="mt-1.5 px-2 text-center text-[11px]">{fallbackLabel}</span>
        )}
      </div>
    );
  }

  return (
    <img
      src={currentSrc}
      alt={alt}
      className={className}
      onError={() => {
        if (onRefreshSrc && !refreshAttemptedRef.current) {
          refreshAttemptedRef.current = true;
          void onRefreshSrc()
            .then((freshUrl) => {
              if (freshUrl) {
                setCurrentSrc(freshUrl);
                setFailed(false);
              } else if (fallbackSrc && currentSrc !== fallbackSrc) {
                setCurrentSrc(fallbackSrc);
              } else {
                setFailed(true);
              }
            })
            .catch(() => {
              if (fallbackSrc && currentSrc !== fallbackSrc) {
                setCurrentSrc(fallbackSrc);
              } else {
                setFailed(true);
              }
            });
          return;
        }
        if (fallbackSrc && currentSrc !== fallbackSrc) {
          setCurrentSrc(fallbackSrc);
        } else {
          setFailed(true);
        }
      }}
      {...rest}
    />
  );
}
