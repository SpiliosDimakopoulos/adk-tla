---- MODULE MC ----
(* The branches of each cfg: a cfg file cannot hold a tuple. *)
EXTENDS AdkReplay
K_ask_ask == <<"ask", "ask">>
K_ask_msgnone_ask == <<"ask", "msgnone", "ask">>
K_ask_value == <<"ask", "value">>
K_ask_value_msgvalue == <<"ask", "value", "msgvalue">>
K_msgnone == <<"msgnone">>
K_msgnone_value == <<"msgnone", "value">>
K_msgvalue == <<"msgvalue">>
K_none == <<"none">>
K_value_value == <<"value", "value">>
K_value_value_msgnone == <<"value", "value", "msgnone">>
====
