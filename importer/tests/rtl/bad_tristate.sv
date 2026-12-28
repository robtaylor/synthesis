// high-impedance values
module bad_tristate (input logic a, en, output wire q);
    assign q = en ? a : 1'bz;
endmodule
