import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const cardVariants = cva(
  "rounded-md transition-[border-color,background-color] duration-100 ease-out",
  {
    variants: {
      variant: {
        flat: "border border-border-default bg-surface-0",
        elevated: "border border-border-default bg-surface-0",
        ghost: "border border-border-subtle bg-surface-1/80",
        interactive:
          "border border-border-default bg-surface-0 hover:border-border-strong hover:bg-surface-1/50",
      },
    },
    defaultVariants: {
      variant: "flat",
    },
  },
);

export interface CardProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof cardVariants> {}

export const Card = React.forwardRef<HTMLDivElement, CardProps>(
  ({ className, variant, ...props }, ref) => (
    <div
      ref={ref}
      className={cn(cardVariants({ variant }), className)}
      {...props}
    />
  ),
);
Card.displayName = "Card";

export { cardVariants };
