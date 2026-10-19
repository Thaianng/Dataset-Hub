import * as React from "react";
import { Button as AntButton } from "antd";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

/* Đỏ Viettel là màu của hành động CHÍNH, không phải màu cảnh báo.
   Hành vi phá huỷ dùng variant "destructive" (đỏ sẫm ngả nâu) để
   người dùng không phải đắn đo trước mọi nút đỏ. */
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[var(--radius-md)] " +
    "text-sm font-semibold transition-colors duration-150 cursor-pointer " +
    "disabled:pointer-events-none disabled:opacity-50 " +
    "[&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary:
          "bg-[var(--color-primary)] text-[var(--color-on-primary)] " +
          "hover:bg-[var(--color-primary-hover)] active:bg-[var(--color-primary-active)] " +
          "shadow-[var(--shadow-sm)]",
        secondary:
          "bg-[var(--color-surface)] text-[var(--color-foreground)] " +
          "border border-[var(--color-border-strong)] " +
          "hover:bg-[var(--color-surface-sunken)]",
        ghost:
          "text-[var(--color-muted-foreground)] " +
          "hover:bg-[var(--color-surface-sunken)] hover:text-[var(--color-foreground)]",
        destructive:
          "bg-[var(--color-destructive)] text-white hover:brightness-110",
        link:
          "text-[var(--color-primary)] underline-offset-4 hover:underline p-0 h-auto font-medium",
      },
      size: {
        sm: "h-8 px-3 text-[13px]",
        md: "h-9 px-4",
        lg: "h-10 px-5",
        icon: "h-9 w-9 p-0",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
  VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({
    className, variant, size, asChild, type, ...props
  }, ref) => {
    if (asChild) return <Slot className={cn(buttonVariants({ variant, size }), className)} ref={ref} {...props} />;
    const antType = variant === "primary" || variant === "destructive" ? "primary" : variant === "ghost" ? "text" : variant === "link" ? "link" : "default";
    return <AntButton ref={ref} className={className} type={antType} htmlType={type}
      danger={variant === "destructive"} size={size === "sm" ? "small" : size === "lg" ? "large" : "middle"}
      {...props} />;
  },
);
Button.displayName = "Button";

export { buttonVariants };
