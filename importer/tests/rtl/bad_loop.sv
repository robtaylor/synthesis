// combinational loop
module bad_loop (input logic [3:0] a, output logic [3:0] y);
    logic [3:0] z;
    assign z = y ^ a;
    assign y = z & a;
endmodule
