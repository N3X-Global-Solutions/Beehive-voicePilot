import type { HTMLAttributes, ReactNode } from 'react'
import s from './Card.module.css'
import { cx } from './cx'

export interface CardProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  title?: ReactNode
  description?: ReactNode
  /** Buttons at the top right of the card. */
  actions?: ReactNode
  /** No padding (tables, section errors). The header gets its own padding and a divider. */
  flush?: boolean
  /** Heading level for the title. Default h2. */
  headingLevel?: 2 | 3
  as?: 'section' | 'div' | 'article'
}

export function Card({
  title,
  description,
  actions,
  flush = false,
  headingLevel = 2,
  as: Tag = 'section',
  className,
  children,
  ...rest
}: CardProps) {
  const H = headingLevel === 2 ? 'h2' : 'h3'
  const hasHead = title != null || actions != null
  return (
    <Tag className={cx(s.card, flush && s.flush, className)} {...rest}>
      {hasHead && (
        <div className={s.head}>
          <div>
            {title != null && <H className={s.title}>{title}</H>}
            {description != null && <p className={s.desc}>{description}</p>}
          </div>
          {actions != null && <div className={s.actions}>{actions}</div>}
        </div>
      )}
      {children}
    </Tag>
  )
}
