import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-[3px] border font-mono font-medium leading-none tracking-tight",
  {
    variants: {
      variant: {
        default:
          "border-border-subtle bg-surface-1 text-text-secondary",
        success:
          "border-status-success/30 bg-status-success/10 text-status-success",
        warning:
          "border-status-warning/35 bg-status-warning/10 text-status-warning",
        danger:
          "border-status-danger/35 bg-status-danger/10 text-status-danger",
        info: "border-accent/25 bg-accent-light text-accent",
        outline:
          "border-border-default bg-transparent text-text-tertiary",
      },
      size: {
        sm: "px-1.5 py-0.5 text-[10.5px]",
        md: "px-2 py-1 text-[11px]",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "sm",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, size, ...props }: BadgeProps) {
  return (
    <span
      className={cn(badgeVariants({ variant, size }), className)}
      {...props}
    />
  );
}

export { badgeVariants };
