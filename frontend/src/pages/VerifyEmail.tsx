import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { supabase } from '@/integrations/supabase/client';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { toast } from 'sonner';
import { Loader2, MailCheck } from 'lucide-react';

const RESEND_SECONDS = 60;

const VerifyEmail = () => {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [email, setEmail] = useState(params.get('email') ?? '');
  const [code, setCode] = useState('');
  const [loading, setLoading] = useState(false);
  const [cooldown, setCooldown] = useState(RESEND_SECONDS);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown(cooldown - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      let { error } = await supabase.auth.verifyOtp({ email, token: code.trim(), type: 'email' });
      if (error) {
        // older Supabase setups issue the signup code under the "signup" type
        ({ error } = await supabase.auth.verifyOtp({ email, token: code.trim(), type: 'signup' }));
      }
      if (error) throw error;
      toast.success('Email verified! Welcome.');
      navigate('/');
    } catch (error: any) {
      toast.error(error.message?.includes('expired') ? 'The code has expired. Send a new one.' : 'Wrong code, please check and try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleResend = async () => {
    const { error } = await supabase.auth.resend({ type: 'signup', email });
    if (error) {
      toast.error(error.message);
      return;
    }
    toast.success('A new code is on its way.');
    setCooldown(RESEND_SECONDS);
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-background via-background to-primary/5 p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <CardTitle className="text-2xl font-bold text-center">Verify your email</CardTitle>
          <CardDescription className="text-center">
            Enter the code we sent to {email || 'your email'}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleVerify} className="space-y-4">
            {!params.get('email') && (
              <div className="space-y-2">
                <Label htmlFor="email">Email</Label>
                <Input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </div>
            )}
            <div className="space-y-2">
              <Label htmlFor="code">Verification code</Label>
              <Input
                id="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 8))}
                required
                minLength={6}
                disabled={loading}
                className="text-center text-lg tracking-widest"
              />
            </div>
            <Button type="submit" className="w-full" disabled={loading || code.length < 6 || !email}>
              {loading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <MailCheck className="mr-2 h-4 w-4" />}
              Verify
            </Button>
          </form>
          <div className="mt-4 flex items-center justify-between text-sm">
            <Button variant="link" className="px-0" disabled={cooldown > 0 || !email} onClick={handleResend}>
              {cooldown > 0 ? `Resend code in ${cooldown}s` : 'Resend code'}
            </Button>
            <Link to="/login" className="text-primary hover:underline font-medium">Back to sign in</Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );
};

export default VerifyEmail;
