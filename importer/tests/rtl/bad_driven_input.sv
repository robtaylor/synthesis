// input 'a' has more than one driver
module bad_driven_input (input logic a, b, c, output logic y);
    assign a = b;
    assign a = c;
    assign y = a;
endmodule
