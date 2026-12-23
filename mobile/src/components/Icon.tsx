import { Feather } from '@expo/vector-icons';
import React from 'react';

import type { IconName } from '../theme/icons';
import { colors } from '../theme/tokens';

export function Icon({
  name,
  size = 18,
  color = colors.inkSoft,
}: {
  name: IconName;
  size?: number;
  color?: string;
}): React.JSX.Element {
  return <Feather name={name} size={size} color={color} />;
}

export type { IconName };
