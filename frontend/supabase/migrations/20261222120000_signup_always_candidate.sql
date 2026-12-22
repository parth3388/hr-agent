-- New sign-ups always get the "candidate" role.
-- The role used to come from user-supplied sign-up metadata, so anyone could sign up as HR.
-- To make someone HR, run (in the Supabase SQL editor):
--   UPDATE public.user_roles SET role = 'hr_admin'
--   WHERE user_id = (SELECT id FROM auth.users WHERE email = 'person@example.com');
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
  INSERT INTO public.profiles (id, full_name)
  VALUES (NEW.id, NEW.raw_user_meta_data->>'full_name');

  INSERT INTO public.user_roles (user_id, role)
  VALUES (NEW.id, 'candidate');

  RETURN NEW;
END;
$$;
