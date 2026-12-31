// division is only supported
module bad_divide (input logic [7:0] a, b, output logic [7:0] q);
    assign q = a / b;
endmodule
