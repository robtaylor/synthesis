// With CLOCKS, each register loads its own clock, inverted for the falling edge. Then the graph that Yosys writes says
// what clock each one has. Without it, nothing changes, but Yosys numbers the registers in the same way.
(* techmap_celltype = "$_DFF_P_" *)
module rising (input C, D, output Q);
  wire clock;
  \$_NOT_ invert (.A(C), .Y(clock));
`ifdef CLOCKS
  \$_DFF_P_ _TECHMAP_REPLACE_ (.C(C), .D(C), .Q(Q));
`else
  \$_DFF_P_ _TECHMAP_REPLACE_ (.C(C), .D(D), .Q(Q));
`endif
endmodule

(* techmap_celltype = "$_DFF_N_" *)
module falling (input C, D, output Q);
  wire clock;
  \$_NOT_ invert (.A(C), .Y(clock));
`ifdef CLOCKS
  \$_DFF_N_ _TECHMAP_REPLACE_ (.C(C), .D(clock), .Q(Q));
`else
  \$_DFF_N_ _TECHMAP_REPLACE_ (.C(C), .D(D), .Q(Q));
`endif
endmodule
