import React, { useEffect, useState } from 'react';
import { UtensilsCrossed } from 'lucide-react';
import { resolveMediaUrl } from '../../lib/api';

interface MenuItemImageProps {
  imageUrl?: string | null;
  alt: string;
  className?: string;
  fallbackLabel?: string;
  iconClassName?: string;
}

export const MenuItemImage: React.FC<MenuItemImageProps> = ({
  imageUrl,
  alt,
  className = 'w-full h-full object-cover',
  fallbackLabel = 'Authentic Dish',
  iconClassName = 'w-8 h-8',
}) => {
  const resolvedUrl = resolveMediaUrl(imageUrl);
  const [hasError, setHasError] = useState(false);

  useEffect(() => {
    setHasError(false);
  }, [resolvedUrl]);

  if (!resolvedUrl || hasError) {
    return (
      <div className="flex flex-col items-center justify-center text-gray-400 p-4 text-center w-full h-full">
        <UtensilsCrossed className={`${iconClassName} mb-1 text-gray-300`} />
        <span className="text-[10px] font-semibold text-gray-400">
          {hasError ? 'Image unavailable' : fallbackLabel}
        </span>
      </div>
    );
  }

  return (
    <img
      src={resolvedUrl}
      alt={alt}
      referrerPolicy="no-referrer"
      className={className}
      onError={() => setHasError(true)}
    />
  );
};

export default MenuItemImage;
