/**
 * Customer Portal - Active Promotions & Coupons Page
 */

import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { customerApi, CustomerPromotion } from '../../services/customerApi';
import { useToast } from '../../context/ToastContext';
import { Tag, Copy, Check, ArrowRight, Sparkles, RefreshCw, ShoppingBag } from 'lucide-react';

export default function CustomerPromotions() {
  const { showToast } = useToast();
  const [promotions, setPromotions] = useState<CustomerPromotion[]>([]);
  const [loading, setLoading] = useState(true);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  useEffect(() => {
    const loadPromotions = async () => {
      try {
        setLoading(true);
        const list = await customerApi.getActivePromotions();
        setPromotions(list || []);
      } catch (err: any) {
        showToast(err?.detail || 'Failed to load active coupons.', 'error');
      } finally {
        setLoading(false);
      }
    };
    loadPromotions();
  }, [showToast]);

  const handleCopyCode = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedCode(code);
      showToast(`Coupon code '${code}' copied! Apply it at checkout.`, 'success');
      setTimeout(() => setCopiedCode(null), 2500);
    } catch {
      showToast(`Use coupon code '${code}' in Cart or Checkout.`, 'info');
    }
  };

  const formatOfferLabel = (promo: CustomerPromotion) => {
    if (promo.discount_percentage > 0) {
      const cap = promo.max_discount_amount ? ` up to ₹${promo.max_discount_amount}` : '';
      return `${promo.discount_percentage}% OFF${cap}`;
    }
    return `FLAT ₹${promo.discount_amount} OFF`;
  };

  return (
    <div className="max-w-5xl mx-auto space-y-8 pb-16">
      {/* Header Banner */}
      <div className="bg-gradient-to-r from-[#166534] to-[#15803d] rounded-3xl p-7 text-white shadow-lg flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="space-y-1.5">
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-white/15 text-amber-200 text-[11px] font-black uppercase tracking-wider">
            <Sparkles className="w-3.5 h-3.5" />
            <span>KitchenVerse Exclusive Offers</span>
          </div>
          <h1 className="text-3xl font-black tracking-tight">Active Coupons & Promo Codes</h1>
          <p className="text-xs text-emerald-100 max-w-xl">
            Copy any active promotion code below or select it directly inside your Cart or Checkout summary.
          </p>
        </div>
        <Link
          to="/menu"
          className="inline-flex items-center justify-center gap-2 px-5 py-3 bg-white text-[#166534] rounded-2xl text-xs font-black hover:bg-emerald-50 transition shadow-sm shrink-0"
        >
          <ShoppingBag className="w-4 h-4" />
          <span>Browse Menu</span>
        </Link>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-20">
          <RefreshCw className="w-8 h-8 text-[#166534] animate-spin" />
        </div>
      ) : promotions.length === 0 ? (
        <div className="bg-white rounded-3xl border border-gray-200 p-12 text-center space-y-3">
          <Tag className="w-10 h-10 text-gray-300 mx-auto" />
          <h3 className="text-lg font-bold text-gray-800">No active coupons right now</h3>
          <p className="text-xs text-gray-500">Check back soon for new discounts and festival offers.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {promotions.map((promo) => {
            const isCopied = copiedCode === promo.code;
            return (
              <div
                key={promo.id}
                className="bg-white rounded-3xl border border-gray-200/90 p-6 shadow-xs hover:shadow-md transition-all flex flex-col justify-between space-y-5"
              >
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="px-3 py-1 rounded-full bg-orange-50 text-orange-700 border border-orange-200 text-xs font-black tracking-wide">
                      {formatOfferLabel(promo)}
                    </span>
                    <span className="text-[11px] font-bold text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full">
                      Active
                    </span>
                  </div>

                  <div>
                    <h2 className="text-lg font-black text-[#172033] leading-snug">{promo.title}</h2>
                    {promo.description && (
                      <p className="text-xs text-gray-600 mt-1 leading-relaxed">{promo.description}</p>
                    )}
                  </div>

                  <div className="pt-1 flex flex-wrap items-center gap-2 text-[11px] text-gray-500 font-semibold">
                    <span>
                      Min. order:{' '}
                      <strong className="text-gray-800">
                        {promo.minimum_order_amount > 0 ? `₹${promo.minimum_order_amount}` : 'None'}
                      </strong>
                    </span>
                    {promo.end_date && (
                      <span>• Valid until {new Date(promo.end_date).toLocaleDateString()}</span>
                    )}
                  </div>
                </div>

                <div className="pt-4 border-t border-dashed border-gray-200 space-y-2.5">
                  <div className="flex items-center justify-between gap-2 bg-gray-50 border border-gray-200 rounded-2xl px-3.5 py-2.5">
                    <span className="font-mono font-black text-sm tracking-widest text-[#166534]">
                      {promo.code}
                    </span>
                    <button
                      type="button"
                      onClick={() => handleCopyCode(promo.code)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-white border border-gray-200 hover:border-[#166534] text-xs font-bold text-gray-700 hover:text-[#166534] transition"
                    >
                      {isCopied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{isCopied ? 'Copied' : 'Copy'}</span>
                    </button>
                  </div>

                  <Link
                    to="/cart"
                    className="w-full py-2.5 px-4 bg-[#166534] hover:bg-emerald-800 text-white rounded-xl text-xs font-bold flex items-center justify-center gap-1.5 transition"
                  >
                    <span>Order & Apply Code</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
