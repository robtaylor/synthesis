// more than one driver
module bad_drivers (input logic a, b, output wire q);
    assign q = a;
    assign q = b;
endmodule
